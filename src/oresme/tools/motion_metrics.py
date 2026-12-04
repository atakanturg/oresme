"""Motion-aware metrics for robot descriptions (tools/robot.py format) and mechanisms: Jacobian conditioning, rigid-body inverse dynamics
(compact recursive Newton-Euler + MuJoCo cross-check), reach envelope / workspace volume, gravity-hold margin, swept volume.
Units: robot descriptions use deg|mm for joint values and mm for lengths in JSON; inside this module torques are N.m (N for prismatic), speeds rad/s (m/s).
Everything is rigid-body; no friction, backlash or gearbox losses unless stated."""
from __future__ import annotations

import math

import numpy as np

from . import robot as rb

G = rb.G


# ------------------------------------------------------------------ Jacobian
def _chain(r, link):
    """Movable joints from the root down to `link` (inclusive path), as dicts."""
    byc = {j["child"]: j for j in r.get("joints", [])}
    out = []
    while link in byc:
        out.append(byc[link]); link = byc[link]["parent"]
    return out[::-1]


def jacobian(r, q, tip=None):
    """Geometric Jacobian 6 x n_movable at the tip (m, rad; world frame): rows 0-2 linear velocity, 3-5 angular. Columns of joints that are not
    ancestors of the tip link are zero."""
    tip = tip or r.get("tip") or {"link": r["joints"][-1]["child"], "xyz_mm": [0, 0, 0]}
    F = rb.fk(r, q)
    p = (F["link"][tip["link"]] @ np.append(np.asarray(tip.get("xyz_mm", [0, 0, 0]), float) / 1000, 1))[:3]
    mv = rb._movable(r)
    anc = {j["name"] for j in _chain(r, tip["link"])}
    J = np.zeros((6, len(mv)))
    for i, j in enumerate(mv):
        if j["name"] not in anc:
            continue
        jf = F["joint"][j["name"]]
        if jf["type"] == "revolute":
            J[:3, i] = np.cross(jf["axis"], p - jf["p"]); J[3:, i] = jf["axis"]
        else:
            J[:3, i] = jf["axis"]
    return J


def jacobian_metrics(r, q_path, kind="position", cond_limit=100.0, sigma_tol=1e-6):
    """Conditioning along a path (list of joint dicts). kind 'position' = 3 x n linear block (any arm), 'full' = 6 x n with the angular rows scaled
    by the tip reach so the rows share units. Manipulability w = prod(singular values) (Yoshikawa), cond = sigma_max/sigma_min over the
    min(rows, cols) singular values (inf when rank-deficient = at a singularity). Returns arrays + summary."""
    conds, ws, smin = [], [], []
    for q in q_path:
        J = jacobian(r, q)
        if kind == "position":
            J = J[:3]
        else:
            tip = rb.tip_position(r, q); base = rb.fk(r, {})["link"][rb._root(r)][:3, 3]
            J = np.vstack([J[:3], J[3:] * max(float(np.linalg.norm(tip - base)), 1e-3)])
        s = np.linalg.svd(J, compute_uv=False)
        k = min(J.shape)
        s = s[:k]
        smin.append(float(s[-1])); ws.append(float(np.prod(s)))
        conds.append(float(s[0] / s[-1]) if s[-1] > sigma_tol else float("inf"))
    c = np.array(conds)
    return {"cond": c, "manipulability": np.array(ws), "sigma_min": np.array(smin),
            "summary": {"jacobian_cond_max": float(c.max()) if len(c) else float("nan"), "manipulability_min": float(min(ws)) if ws else float("nan"),
                        "near_singular_fraction": float(np.mean(c > cond_limit)) if len(c) else float("nan")}}


def jacobian_fd(r, q, eps=1e-6):
    """Finite-difference position Jacobian (m/rad | m/m) for validating jacobian()."""
    mv = rb._movable(r)
    base = rb.tip_position(r, q)
    J = np.zeros((3, len(mv)))
    for i, j in enumerate(mv):
        d = eps if j.get("type", "revolute") == "prismatic" else math.degrees(eps)      # joint units: mm for prismatic -> eps m = 1000 eps mm
        step = eps * 1000 if j.get("type", "revolute") == "prismatic" else d
        qq = dict(q); qq[j["name"]] = qq.get(j["name"], 0.0) + step
        J[:, i] = (rb.tip_position(r, qq) - base) / eps
    return J


# ------------------------------------------------------------------ inverse dynamics (recursive Newton-Euler in the world frame)
def inverse_dynamics(r, props, q, qd, qdd, g=G):
    """Joint generalised forces tau (N.m revolute, N prismatic), dict name -> value, for joint positions q {name: deg|mm}, velocities qd and
    accelerations qdd {name: rad/s, rad/s2 | m/s, m/s2}. Link i: F = m (a_c - g_vec), N = I w' + w x I w; tau_j = axis_j . sum_{k in subtree(j)} ((c_k - p_j) x F_k + N_k)
    (prismatic: axis_j . sum F_k). Gravity is -z. Rigid links; joint friction/armature not included."""
    F = rb.fk(r, q)
    root = rb._root(r)
    gv = np.array([0, 0, -g])
    o0 = F["link"][root][:3, 3]
    K = {root: dict(w=np.zeros(3), al=np.zeros(3), v=np.zeros(3), a=np.zeros(3), o=o0)}
    pending = list(r.get("joints", []))
    jinfo = {}
    while pending:
        rest = []
        for j in pending:
            P = K.get(j["parent"])
            if P is None:
                rest.append(j); continue
            T = F["link"][j["child"]]
            oc = T[:3, 3]
            rr = oc - P["o"]
            v = P["v"] + np.cross(P["w"], rr)
            a = P["a"] + np.cross(P["al"], rr) + np.cross(P["w"], np.cross(P["w"], rr))
            w, al = P["w"].copy(), P["al"].copy()
            typ = j.get("type", "revolute")
            if typ != "fixed":
                ax = F["joint"][j["name"]]["axis"]
                d, dd = qd.get(j["name"], 0.0), qdd.get(j["name"], 0.0)
                if typ == "revolute":
                    al = al + ax * dd + np.cross(P["w"], ax) * d
                    w = w + ax * d
                else:
                    v = v + ax * d
                    a = a + ax * dd + 2 * np.cross(P["w"], ax) * d
                jinfo[j["name"]] = (typ, ax, F["joint"][j["name"]]["p"])
            K[j["child"]] = dict(w=w, al=al, v=v, a=a, o=oc)
        if len(rest) == len(pending):
            raise rb.RobotError("disconnected joints")
        pending = rest
    wrench = {}      # per link: (c_world, F, N)
    for l in r["links"]:
        n = l["name"]
        p, k = props[n], K[n]
        T = F["link"][n]
        c = (T @ np.append(p["com"], 1))[:3]
        rc = c - k["o"]
        ac = k["a"] + np.cross(k["al"], rc) + np.cross(k["w"], np.cross(k["w"], rc))
        Iw = T[:3, :3] @ p["I"] @ T[:3, :3].T
        wrench[n] = (c, p["mass"] * (ac - gv), Iw @ k["al"] + np.cross(k["w"], Iw @ k["w"]))
    tau = {}
    for j in rb._movable(r):
        typ, ax, pj = jinfo[j["name"]]
        t = 0.0
        for ln in rb.subtree(r, j["child"]):
            c, Fk, Nk = wrench[ln]
            t += float(ax @ (np.cross(c - pj, Fk) + Nk)) if typ == "revolute" else float(ax @ Fk)
        tau[j["name"]] = t
    return tau


def trajectory_dynamics(r, props, t, q, qd, qdd, names=None, g=G):
    """Inverse dynamics along a sampled trajectory. q/qd/qdd are (N, n) arrays in the harness units (deg|mm, deg/s|mm/s, deg/s2|mm/s2) in
    `names` order (default movable joints). Returns {'tau': (N, n), 'peak': per-joint max |tau|, 'rms': per-joint rms}."""
    mv = rb._movable(r)
    names = names or [j["name"] for j in mv]
    rev = {j["name"]: j.get("type", "revolute") == "revolute" for j in mv}
    sc = np.array([math.pi / 180 if rev[n] else 1e-3 for n in names])
    out = np.zeros((len(t), len(names)))
    for i in range(len(t)):
        tau = inverse_dynamics(r, props, dict(zip(names, q[i])), dict(zip(names, qd[i] * sc)), dict(zip(names, qdd[i] * sc)), g)
        out[i] = [tau[n] for n in names]
    return {"tau": out, "peak": np.abs(out).max(0), "rms": np.sqrt((out ** 2).mean(0)), "names": names}


def mujoco_inverse(r, props, q, qd, qdd, g=G):
    """The same generalised forces from MuJoCo mj_inverse (independent implementation: cross-check of inverse_dynamics). Raises if MuJoCo is missing."""
    if rb.mujoco is None:
        raise RuntimeError("mujoco not installed")
    mujoco = rb.mujoco
    model = mujoco.MjModel.from_xml_string(rb._mjcf(r, props, q, 0.0, 0.0, armature=0.0))
    model.opt.gravity[:] = [0, 0, -g]
    d = mujoco.MjData(model)
    out = {}
    for j in rb._movable(r):
        jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, j["name"])
        d.qpos[model.jnt_qposadr[jid]] = rb._qval(j, q.get(j["name"], 0.0))
        d.qvel[model.jnt_dofadr[jid]] = qd.get(j["name"], 0.0)
        d.qacc[model.jnt_dofadr[jid]] = qdd.get(j["name"], 0.0)
    mujoco.mj_inverse(model, d)
    for j in rb._movable(r):
        jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, j["name"])
        out[j["name"]] = float(d.qfrc_inverse[model.jnt_dofadr[jid]])
    return out


# ------------------------------------------------------------------ workspace (batch FK + Monte-Carlo over joint limits)
def _rot_batch(ax, ang):
    ax = np.asarray(ax, float) / np.linalg.norm(ax)
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    s, c = np.sin(ang)[:, None, None], np.cos(ang)[:, None, None]
    return np.eye(3)[None] + s * K[None] + (1 - c) * (K @ K)[None]


def tip_batch(r, Q, names=None):
    """Tip positions (N, 3) in m for joint matrix Q (N, n) in `names` order (default movable joints; unlisted joints at 0). Vectorised FK."""
    tip = r.get("tip") or {"link": r["joints"][-1]["child"], "xyz_mm": [0, 0, 0]}
    mv = rb._movable(r)
    names = names or [j["name"] for j in mv]
    col = {n: i for i, n in enumerate(names)}
    N = len(Q)
    T = np.tile(np.eye(4), (N, 1, 1))
    for j in _chain(r, tip["link"]):
        T = T @ rb._joint_T0(j)[None]
        typ = j.get("type", "revolute")
        if typ == "fixed":
            continue
        v = Q[:, col[j["name"]]] if j["name"] in col else np.zeros(N)
        ax = np.asarray(j.get("axis", [0, 0, 1]), float); ax = ax / np.linalg.norm(ax)
        M = np.tile(np.eye(4), (N, 1, 1))
        if typ == "revolute":
            M[:, :3, :3] = _rot_batch(ax, np.radians(v))
        else:
            M[:, :3, 3] = ax[None] * (v / 1000)[:, None]
        T = T @ M
    p = np.asarray(tip.get("xyz_mm", [0, 0, 0]), float) / 1000
    return T[:, :3, :3] @ p + T[:, :3, 3]


def workspace(r, n=400000, voxel_m=None, seed=0):
    """Monte-Carlo reach envelope: uniform sampling inside the declared joint limits (+ every limit/zero corner of the first joints), batch FK.
    Volume = mean of the occupied-voxel volume (upper) and the fully-interior-voxel volume (lower), voxel = reach/40 by default; the bounds are
    returned too. RESOLUTION-DEPENDENT; samples are uniform in joint space, not in space (sparse regions can look empty). Also the convex-hull volume (an upper bound on
    the envelope when the workspace has holes). `convergence` = relative change of the voxel volume between half and full sample set."""
    mv = rb._movable(r)
    lim = np.array([rb._limits(j) for j in mv])
    rng = np.random.default_rng(seed)
    Q = lim[:, 0] + rng.random((n, len(mv))) * (lim[:, 1] - lim[:, 0])
    P = tip_batch(r, Q)
    base = rb.fk(r, {})["link"][rb._root(r)][:3, 3]
    reach = np.linalg.norm(P - base, axis=1)
    h = voxel_m or max(float(reach.max()), 1e-3) / 40
    def bounds(pts):
        """(inner, outer) volume: voxels whose 6 neighbours are all occupied vs all occupied voxels; the estimate is their mean (boundary-bias cancels to 2nd order)."""
        idx = np.unique(np.floor(pts / h).astype(np.int64), axis=0)
        off = idx.min(0) - 1
        dim = idx.max(0) - off + 2
        key = lambda a: (a[:, 0] * dim[1] + a[:, 1]) * dim[2] + a[:, 2]   # noqa: E731
        occ = key(idx - off)
        inner = np.ones(len(idx), bool)
        for d in np.vstack([np.eye(3, dtype=np.int64), -np.eye(3, dtype=np.int64)]):
            inner &= np.isin(key(idx - off + d), occ)
        return inner.sum() * h ** 3, len(idx) * h ** 3
    lo_f, hi_f = bounds(P)
    lo_h, hi_h = bounds(P[: n // 2])
    v_full, v_half = (lo_f + hi_f) / 2, (lo_h + hi_h) / 2
    try:
        from scipy.spatial import ConvexHull
        hull = float(ConvexHull(P).volume)
    except Exception:
        hull = float("nan")
    return {"workspace_volume_m3": v_full, "workspace_volume_bounds_m3": (lo_f, hi_f), "workspace_hull_volume_m3": hull, "reach_max_mm": float(reach.max()) * 1000, "reach_min_mm": float(reach.min()) * 1000,
            "convergence": abs(v_full - v_half) / max(v_full, 1e-12), "voxel_m": h, "n": n, "bbox_m": (P.min(0), P.max(0)), "P": P, "Q": Q}


# ------------------------------------------------------------------ gravity-hold torque vs actuator rating
def joint_rating(j):
    """Rated continuous holding torque of a joint (N.m): `torque_max_nm`, else motor DB rated torque x gear ratio x efficiency from
    j['motor'] = {'id', 'gear_ratio', 'efficiency'}; None if nothing is declared."""
    if j.get("torque_max_nm") is not None:
        return float(j["torque_max_nm"])
    mo = j.get("motor")
    if mo:
        from . import actuators as act
        m = act.get_motor(mo["id"])
        return float(m["rated_torque_nm"]) * float(mo.get("gear_ratio", 1.0)) * float(mo.get("efficiency", 0.9))
    return None


def gravity_hold(r, props, poses=None, n_samples=1500, seed=0):
    """Per-joint worst static gravity torque over `poses` (list of joint dicts) or, if empty, over seeded workspace samples + the zero pose, and the
    margin rating/torque against joint_rating(). Returns {'torque': {joint: max|tau|}, 'margin': {joint: ...}, 'worst_pose': {joint: q}}."""
    mv = rb._movable(r)
    if not poses:
        ws = rb.sample_workspace(r, n_samples, seed)
        poses = [dict(zip(ws["joints"], row)) for row in ws["Q"]]
    worst, wp = {j["name"]: 0.0 for j in mv}, {}
    for q in poses:
        tau = rb.static_torques(r, props, q)
        for k, v in tau.items():
            if abs(v) > worst[k]:
                worst[k], wp[k] = abs(v), q
    margin = {}
    for j in mv:
        rt = joint_rating(j)
        if rt is not None:
            margin[j["name"]] = rt / worst[j["name"]] if worst[j["name"]] > 1e-12 else float("inf")
    return {"torque": worst, "margin": margin, "worst_pose": wp}


# ------------------------------------------------------------------ swept volume by exact column integration
def _tessellate(solid, tol=0.1):
    v, t = solid.tessellate(tol)
    return np.array([[p.X, p.Y, p.Z] for p in v]), np.array(t, dtype=int)


def _columns(V, T, h, jit, out):
    """Add to `out` {(ix, iy): [(z0, z1), ...]} the z-intervals inside a closed triangle mesh along vertical rays on the lattice (i+.5+jit)h (even-odd)."""
    cross = {}
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    for a, b, c in zip(A, B, C):
        x0, x1 = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
        y0, y1 = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
        ix = np.arange(math.floor(x0 / h - 0.5 - jit), math.ceil(x1 / h - 0.5 - jit) + 1)
        iy = np.arange(math.floor(y0 / h - 0.5 - jit), math.ceil(y1 / h - 0.5 - jit) + 1)
        X, Y = np.meshgrid((ix + 0.5 + jit) * h, (iy + 0.5 + jit) * h, indexing="ij")
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (X - c[0]) + (c[0] - b[0]) * (Y - c[1])) / d
        l2 = ((c[1] - a[1]) * (X - c[0]) + (a[0] - c[0]) * (Y - c[1])) / d
        l3 = 1 - l1 - l2
        m = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        if not m.any():
            continue
        z = l1 * a[2] + l2 * b[2] + l3 * c[2]
        ii, jj = np.nonzero(m)
        for i_, j_ in zip(ii, jj):
            cross.setdefault((int(ix[i_]), int(iy[j_])), []).append(float(z[i_, j_]))
    for k, zs in cross.items():
        zs.sort()
        if len(zs) % 2:
            zs = zs[:-1]          # grazing double-hit parity glitch: drop the last crossing
        out.setdefault(k, []).extend((zs[i], zs[i + 1]) for i in range(0, len(zs), 2))


def swept_volume(meshes, transforms, pitch=1.0, jitter=0.1234567):
    """Volume (mm3) of the union of the closed triangle meshes `meshes` {label: (V, T)} moved by each pose in `transforms` (list of {label: 4x4}).
    Exact in z, lattice-discretised in x,y (error ~ pitch / feature size). Union over poses is the interval union per column. Poses should be
    dense enough that consecutive copies overlap (the union of discrete poses under-estimates a continuous sweep otherwise)."""
    cols = {}
    for Tm in transforms:
        for lab, (V, T) in meshes.items():
            M = Tm[lab]
            _columns(V @ M[:3, :3].T + M[:3, 3], T, pitch, jitter, cols)
    total = 0.0
    for iv in cols.values():
        iv.sort()
        cur0, cur1 = iv[0]
        for a, b in iv[1:]:
            if a <= cur1:
                cur1 = max(cur1, b)
            else:
                total += cur1 - cur0; cur0, cur1 = a, b
        total += cur1 - cur0
    return total * pitch * pitch


# ------------------------------------------------------------------ PoseCase.extra -> metrics
def pose_extras(r, props, extra, step=None):
    """{metric: (value, evidence)}, lines for PoseCase.extra: workspace, jacobian, gravity_hold, trajectory (see spec.PoseCase)."""
    from . import trajectory as tj
    M, lines = {}, []
    mv = rb._movable(r)
    names = [j["name"] for j in mv]
    on = lambda k: extra.get(k) is not None and extra.get(k) is not False   # noqa: E731  ({} = on with defaults)
    if on("workspace"):
        cfg = extra["workspace"] if isinstance(extra["workspace"], dict) else {}
        ws = workspace(r, int(cfg.get("n", 300000)), cfg.get("voxel_m"))
        M["workspace_volume_m3"] = (float(ws["workspace_volume_m3"]), "calculated")
        lines.append(f"workspace volume {ws['workspace_volume_m3']:.4g} m3 (voxel bounds {ws['workspace_volume_bounds_m3'][0]:.4g}..{ws['workspace_volume_bounds_m3'][1]:.4g}, hull {ws['workspace_hull_volume_m3']:.4g}, "
                     f"convergence {ws['convergence']:.2%}, n={ws['n']}, voxel {ws['voxel_m'] * 1000:.1f} mm) [Monte-Carlo over joint limits, resolution-dependent]")
    tr = None
    t = extra.get("trajectory")
    if t:
        wps = t["waypoints"]
        vm = t.get("vmax") or {j["name"]: float(j.get("velocity", 90.0)) for j in mv}
        am = t.get("amax", 360.0)
        full = [{n: float(w.get(n, 0.0)) for n in names} for w in wps]
        tr = (tj.ptp(full[0], full[1], vm, am, t.get("jmax"), t.get("profile", "trapezoid"), names=names) if len(full) == 2
              else tj.via(full, vm, am, t.get("jmax"), t.get("mode", "stop"), t.get("profile", "scurve"), names=names))
        d = trajectory_dynamics(r, props, tr.t, tr.q, tr.qd, tr.qdd, names)
        M["joint_peak_torque_nm"] = (float(d["peak"].max()), "calculated")
        M["joint_peak_speed_deg_s"] = (float(np.abs(tr.qd).max()), "calculated")
        M["joint_peak_accel_deg_s2"] = (float(np.abs(tr.qdd).max()), "calculated")
        M["path_duration_s"] = (float(tr.t[-1]), "calculated")
        lines.append(f"trajectory {tr.info.get('profile')} {tr.info.get('mode', 'ptp')}: {tr.t[-1]:.3f} s; inverse-dynamics peak torque per joint " + ", ".join(f"{n}={v:.4g}" for n, v in zip(names, d['peak'])))
        for j, pk in zip(mv, d["peak"]):
            rt = joint_rating(j)
            if rt is not None and pk > rt:
                lines.append(f"joint {j['name']}: trajectory peak {pk:.4g} exceeds rating {rt:.4g}")
        if rb.mujoco is not None:
            try:
                idx = np.unique(np.linspace(0, len(tr.t) - 1, 60).astype(int))
                sc = np.array([math.pi / 180 if j.get("type", "revolute") == "revolute" else 1e-3 for j in mv])
                pk = max(max(abs(v) for v in mujoco_inverse(r, props, dict(zip(names, tr.q[i])), dict(zip(names, tr.qd[i] * sc)), dict(zip(names, tr.qdd[i] * sc))).values()) for i in idx)
                M["sim_inverse_torque_peak_nm"] = (float(pk), "simulated")
                lines.append(f"MuJoCo {rb.mujoco.__version__} mj_inverse cross-check on 60 samples: peak {pk:.4g}")
            except Exception as e:
                lines.append(f"MuJoCo inverse check failed: {type(e).__name__}: {e}")
        if (step or any("step" in l for l in r["links"])) and any("solid" in l for l in r["links"]):
            try:
                ck = tj.robot_checker(r, step, float(t.get("tol_mm3", 0.5)))
                res = tj.check_trajectory(ck, tr, {j["name"]: rb._limits(j) for j in mv}, float(t.get("check_step", 3.0)))
                M["path_collision_free"] = (1.0 if res["verdict"] == "clear" else 0.0, "calculated")
                lines.append(f"path check: {res['verdict']}" + (f" at t={res.get('t_s', float('nan')):.3f} s pair {res['pair']} pose {res['first_pose']}" if res["first_pose"] else ""))
            except Exception as e:
                lines.append(f"path collision check failed: {type(e).__name__}: {e}")
    jx = extra.get("jacobian")
    if on("jacobian"):
        cfg = jx if isinstance(jx, dict) else {}
        poses = cfg.get("poses") or ([dict(zip(names, q)) for q in tr.q[:: max(1, len(tr.t) // 200)]] if tr is not None else
                                      [dict(zip(names, row)) for row in rb.sample_workspace(r, 300)["Q"]])
        jm = jacobian_metrics(r, poses, cfg.get("kind", "position"), float(cfg.get("cond_limit", 100.0)))
        for k, v in jm["summary"].items():
            M[k] = (v, "calculated")
        lines.append(f"Jacobian ({cfg.get('kind', 'position')}, {len(poses)} poses): cond max {jm['summary']['jacobian_cond_max']:.4g}, manipulability min {jm['summary']['manipulability_min']:.4g}, "
                     f"near-singular {jm['summary']['near_singular_fraction']:.1%}")
    if on("gravity_hold") or (any(joint_rating(j) is not None for j in mv) and extra.get("gravity_hold", True) is not False):
        cfg = extra["gravity_hold"] if isinstance(extra.get("gravity_hold"), dict) else {}
        gh = gravity_hold(r, props, cfg.get("poses"), int(cfg.get("n", 800)))
        M["gravity_hold_torque_nm"] = (float(max(gh["torque"].values())), "calculated")
        if gh["margin"]:
            M["gravity_hold_margin_min"] = (float(min(gh["margin"].values())), "calculated")
        lines.append("gravity hold, worst over " + ("given poses" if cfg.get("poses") else "seeded workspace samples") + ": " + ", ".join(
            f"{n}={v:.4g} N.m" + (f" (margin {gh['margin'][n]:.2f})" if n in gh["margin"] else "") for n, v in gh["torque"].items()))
    bal = extra.get("balance")
    if bal:      # legged balance at the given pose: foot contact points (link-frame mm) -> support polygon; COM from the link props
        from . import balance as bl
        qb = {n: float(v) for n, v in (bal.get("joints") or {}).items()}
        F = rb.fk(r, qb)
        pts = np.array([(F["link"][ft["link"]] @ np.append(np.asarray(p, float) / 1000, 1))[:3] for ft in bal["feet"] for p in ft["points_mm"]])
        mt = sum(p["mass"] for p in props.values())
        com = sum(p["mass"] * (F["link"][n] @ np.append(p["com"], 1))[:3] for n, p in props.items()) / mt
        M["static_stability_margin"] = (float(bl.static_stability_margin(com[:2], pts[:, :2])), "calculated")
        zc = float(com[2] - pts[:, 2].mean())
        acc = np.asarray(bal.get("com_accel_m_s2", [0.0, 0.0]), float)
        zmp = bl.lipm_zmp(com[:2], acc, zc)
        M["zmp_margin"] = (float(bl.zmp_margin(zmp, pts[:, :2])), "calculated")
        tau_b = rb.static_torques(r, props, qb)
        ratios = [abs(tau_b[j["name"]]) / float(joint_rating(j)) for j in mv if joint_rating(j)]
        if ratios:
            M["torque_saturation_ratio"] = (float(max(ratios)), "calculated")
        lines.append(f"balance: COM ({com[0]:.4f}, {com[1]:.4f}, h={zc:.4f}) m, static stability margin {M['static_stability_margin'][0] * 1000:.1f} mm, "
                     f"LIPM ZMP margin {M['zmp_margin'][0] * 1000:.1f} mm (COM accel {acc.tolist()} m/s2)")
    return M, lines
