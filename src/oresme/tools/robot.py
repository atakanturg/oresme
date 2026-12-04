"""Kinematic-chain tools: URDF/SDF export, forward kinematics, reach sampling, static gravity joint torque and an optional MuJoCo hold check.
Robot description (JSON, lengths in mm, angles in deg, masses in g):
 {"name","links":[{"name","mass_g"+"length_mm"(slender rod along +x, ASSUMED) | "solid":i / "step":path (+"density_g_cm3"): CAD volume/COM/inertia}],
  "joints":[{"name","parent","child","type":"revolute|prismatic|fixed","origin_xyz_mm","origin_rpy_deg","axis","lower","upper","torque_max_nm","velocity"}],
  "tip":{"link","xyz_mm"}}
Statics are 'calculated'; MuJoCo results are 'simulated' (rigid links: deflection is servo compliance only, not link bending)."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

G = 9.80665
SAMPLES = 4000
KP_DEFAULT = 200.0     # N.m/rad position-servo stiffness for the hold simulation (harness default, overridable only by the spec)
try:
    import mujoco
except ImportError:      # optional dependency: statics still work
    mujoco = None


class RobotError(ValueError):
    pass


def validate(r: dict) -> dict:
    links = {l["name"] for l in r.get("links", [])}
    if not links:
        raise RobotError("robot needs links")
    children = set()
    for j in r.get("joints", []):
        if j.get("type", "revolute") not in ("revolute", "prismatic", "fixed"):
            raise RobotError(f"joint {j.get('name')}: type must be revolute|prismatic|fixed")
        if j["parent"] not in links or j["child"] not in links:
            raise RobotError(f"joint {j['name']}: unknown parent/child link")
        if j["child"] in children:
            raise RobotError(f"link {j['child']} has two parents (closed loops are not supported)")
        children.add(j["child"])
    roots = links - children
    if len(roots) != 1:
        raise RobotError(f"need exactly one root link, got {sorted(roots)}")
    tip = r.get("tip")
    if tip and tip["link"] not in links:
        raise RobotError("tip link unknown")
    return r


def _root(r: dict) -> str:
    return next(iter({l["name"] for l in r["links"]} - {j["child"] for j in r.get("joints", [])}))


def _rot(axis, ang) -> np.ndarray:
    a = np.asarray(axis, float); a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K


def _rpy(rpy_deg) -> np.ndarray:
    r, p, y = np.radians(rpy_deg)
    return _rot([0, 0, 1], y) @ _rot([0, 1, 0], p) @ _rot([1, 0, 0], r)


def _T(R=None, p=None) -> np.ndarray:
    T = np.eye(4)
    if R is not None:
        T[:3, :3] = R
    if p is not None:
        T[:3, 3] = p
    return T


def link_props(link: dict, step: str | Path | None = None) -> dict:
    """mass kg, COM m (link frame), inertia about COM kg.m2 (link axes), source."""
    if "solid" in link or "step" in link:
        from build123d import import_step
        path = link.get("step") or step
        if path in (None, "@design"):
            path = step
        if not path:
            raise RobotError(f"link {link['name']}: needs a built STEP (run build) or a 'step' path")
        shape = import_step(str(path))
        if "solid" in link:
            ss = shape.solids()
            if not 0 <= int(link["solid"]) < len(ss):
                raise RobotError(f"link {link['name']}: solid index out of range (STEP has {len(ss)} solids)")
            shape = ss[int(link["solid"])]
        rho = float(link.get("density_g_cm3", 1.24)) * 1e-6      # kg/mm3
        from build123d import CenterOf
        com = np.array(list(shape.center(CenterOf.MASS))) / 1000
        I = np.array(shape.matrix_of_inertia, float) * rho * 1e-6   # mm^5 (unit density) -> kg.m2
        return {"mass": float(shape.volume) * rho, "com": com, "I": I, "source": "CAD (build123d B-rep volume, COM, inertia)"}
    m = float(link["mass_g"]) / 1000
    L, rad = float(link.get("length_mm", 0)) / 1000, float(link.get("radius_mm", 5)) / 1000
    Iyz = m * (L * L / 12 + rad * rad / 4)
    return {"mass": m, "com": np.array([L / 2, 0, 0]), "I": np.diag([m * rad * rad / 2, Iyz, Iyz]),
            "source": "ASSUMED slender uniform rod along +x (explicit mass_g, not CAD)"}


def all_props(r: dict, step=None) -> dict[str, dict]:
    return {l["name"]: link_props(l, step) for l in r["links"]}


def _joint_T0(j: dict) -> np.ndarray:
    return _T(_rpy(j.get("origin_rpy_deg", [0, 0, 0])), np.asarray(j.get("origin_xyz_mm", [0, 0, 0]), float) / 1000)


def _qval(j: dict, q: float) -> float:   # joint JSON: revolute deg, prismatic mm -> rad / m
    return math.radians(q) if j.get("type", "revolute") == "revolute" else q / 1000


def fk(r: dict, q: dict[str, float] | None = None) -> dict:
    """World transforms of every link and joint frame. q: joint name -> deg (revolute) or mm (prismatic); missing = 0."""
    q = q or {}
    T = {_root(r): np.eye(4)}
    J = {}
    pending = list(r.get("joints", []))
    while pending:
        rest = []
        for j in pending:
            if j["parent"] not in T:
                rest.append(j); continue
            Tj = T[j["parent"]] @ _joint_T0(j)
            ax = np.asarray(j.get("axis", [0, 0, 1]), float); ax = ax / np.linalg.norm(ax)
            typ, v = j.get("type", "revolute"), _qval(j, q.get(j["name"], 0.0))
            M = _T(_rot(ax, v)) if typ == "revolute" else _T(None, ax * v) if typ == "prismatic" else np.eye(4)
            T[j["child"]] = Tj @ M
            J[j["name"]] = {"p": Tj[:3, 3], "axis": Tj[:3, :3] @ ax, "type": typ}
        if len(rest) == len(pending):
            raise RobotError("disconnected joints")
        pending = rest
    return {"link": T, "joint": J}


def tip_position(r: dict, q=None) -> np.ndarray:
    tip = r.get("tip") or {"link": r["joints"][-1]["child"], "xyz_mm": [0, 0, 0]}
    return (fk(r, q)["link"][tip["link"]] @ np.append(np.asarray(tip.get("xyz_mm", [0, 0, 0]), float) / 1000, 1))[:3]


def _movable(r: dict) -> list[dict]:
    return [j for j in r.get("joints", []) if j.get("type", "revolute") != "fixed"]


def _limits(j: dict) -> tuple[float, float]:
    typ = j.get("type", "revolute")
    return float(j.get("lower", -180 if typ == "revolute" else -100)), float(j.get("upper", 180 if typ == "revolute" else 100))


def sample_workspace(r: dict, n: int = SAMPLES, seed: int = 0) -> dict:
    """Seeded uniform joint sampling (+ every joint-limit corner of the first 10 DOF are not enumerated). Returns configs and tip positions (m)."""
    rng = np.random.default_rng(seed)
    mv = _movable(r)
    lim = np.array([_limits(j) for j in mv])
    Q = lim[:, 0] + rng.random((n, len(mv))) * (lim[:, 1] - lim[:, 0])
    Q = np.vstack([Q, lim[:, 0], lim[:, 1], np.clip(np.zeros(len(mv)), lim[:, 0], lim[:, 1])])
    P = np.array([tip_position(r, {j["name"]: q for j, q in zip(mv, row)}) for row in Q])
    base = fk(r, {})["link"][_root(r)][:3, 3]
    return {"joints": [j["name"] for j in mv], "Q": Q, "P": P, "reach": np.linalg.norm(P - base, axis=1)}


def with_payload(r: dict, props: dict[str, dict], payload_kg: float) -> dict[str, dict]:
    """Merge a point payload at the tip into the tip link (mass, COM and inertia by parallel axis)."""
    if payload_kg <= 0:
        return props
    tip = r.get("tip") or {"link": r["joints"][-1]["child"], "xyz_mm": [0, 0, 0]}
    p = dict(props[tip["link"]])
    pt = np.asarray(tip.get("xyz_mm", [0, 0, 0]), float) / 1000
    m = p["mass"] + payload_kg
    c = (p["mass"] * p["com"] + payload_kg * pt) / m
    def par(mm, d): return mm * (np.dot(d, d) * np.eye(3) - np.outer(d, d))
    p["I"] = p["I"] + par(p["mass"], p["com"] - c) + par(payload_kg, pt - c)
    p["mass"], p["com"] = m, c
    return {**props, tip["link"]: p}


def subtree(r: dict, link: str) -> set[str]:
    out, stack = set(), [link]
    while stack:
        l = stack.pop(); out.add(l)
        stack += [j["child"] for j in r.get("joints", []) if j["parent"] == l]
    return out


def static_torques(r: dict, props: dict[str, dict], q: dict | None = None, g: float = G) -> dict[str, float]:
    """Gravity holding torque (N.m, prismatic N) each movable joint must supply, from the link masses/COMs: tau = -z . sum r x (m g)."""
    F = fk(r, q)
    gv = np.array([0, 0, -g])
    out = {}
    for j in _movable(r):
        jf, tot = F["joint"][j["name"]], 0.0
        for ln in subtree(r, j["child"]):
            c = (F["link"][ln] @ np.append(props[ln]["com"], 1))[:3]
            m = props[ln]["mass"]
            tot += float(np.dot(jf["axis"], np.cross(c - jf["p"], m * gv))) if jf["type"] == "revolute" else float(np.dot(jf["axis"], m * gv))
        out[j["name"]] = -tot
    return out


# ---------------- MuJoCo hold check ----------------
def _mjcf(r: dict, props: dict[str, dict], q: dict, kp: float, kd: float, armature: float = 1e-4) -> str:
    root = ET.Element("mujoco")
    ET.SubElement(root, "option", timestep="0.002", gravity=f"0 0 {-G}")
    wb = ET.SubElement(root, "worldbody")
    act = ET.SubElement(root, "actuator")
    tip = r.get("tip") or {"link": r["joints"][-1]["child"], "xyz_mm": [0, 0, 0]}
    jbp = {j["child"]: j for j in r.get("joints", [])}

    def add(parent_el, link):
        j = jbp.get(link)
        pos, quat = ([0, 0, 0], [1, 0, 0, 0])
        if j:
            T0 = _joint_T0(j); pos = T0[:3, 3]; quat = np.zeros(4); mujoco.mju_mat2Quat(quat, T0[:3, :3].flatten())
        b = ET.SubElement(parent_el, "body", name=link, pos=" ".join(f"{x:.9g}" for x in pos), quat=" ".join(f"{x:.9g}" for x in quat))
        if j and j.get("type", "revolute") != "fixed":
            ax = " ".join(f"{x:.9g}" for x in j.get("axis", [0, 0, 1]))
            ET.SubElement(b, "joint", name=j["name"], type="hinge" if j.get("type", "revolute") == "revolute" else "slide", axis=ax, damping=f"{kd:.6g}", armature=f"{armature:.6g}")
            ET.SubElement(act, "position", joint=j["name"], kp=f"{kp:.6g}", kv="0")
        p = props[link]
        I = p["I"]
        ET.SubElement(b, "inertial", pos=" ".join(f"{x:.9g}" for x in p["com"]), mass=f"{max(p['mass'], 1e-6):.9g}",
                      fullinertia=" ".join(f"{x:.9g}" for x in (I[0, 0], I[1, 1], I[2, 2], I[0, 1], I[0, 2], I[1, 2])))
        if link == tip["link"]:
            ET.SubElement(b, "site", name="tip", pos=" ".join(f"{x / 1000:.9g}" for x in tip.get("xyz_mm", [0, 0, 0])), size="0.002")
        for c in [x["child"] for x in r.get("joints", []) if x["parent"] == link]:
            add(b, c)
    add(wb, _root(r))
    return ET.tostring(root, encoding="unicode")


def mujoco_hold(r: dict, props: dict[str, dict], q: dict, kp: float = KP_DEFAULT, horizon_s: float = 2.0, mass_perturb=(0.8, 1.0, 1.2)) -> dict:
    """Hold the commanded pose against gravity with position servos (fixed kp, damping, dt, horizon). Peak servo torque is the max over the
    +/-20 % mass perturbations; tip deflection is the final tip offset from the commanded pose (rigid links)."""
    if mujoco is None:
        raise RuntimeError("mujoco not installed")
    mv = _movable(r)
    kd = 0.05 * kp    # joint damping fixed by the harness (well over-damped for arms of this size: no overshoot in the peak)
    model = mujoco.MjModel.from_xml_string(_mjcf(r, props, q, kp, kd))
    base_m, base_i = model.body_mass.copy(), model.body_inertia.copy()
    target = np.array([_qval(j, q.get(j["name"], 0.0)) for j in mv])
    ref = tip_position(r, q)
    res = []
    for s in mass_perturb:
        model.body_mass[:], model.body_inertia[:] = base_m * s, base_i * s
        d = mujoco.MjData(model)
        d.qpos[:] = target; d.ctrl[:] = target
        mujoco.mj_forward(model, d)
        peak = np.zeros(len(mv))
        for _ in range(int(horizon_s / model.opt.timestep)):
            mujoco.mj_step(model, d)
            peak = np.maximum(peak, np.abs(d.actuator_force))
        sid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "tip")
        res.append({"scale": s, "peak": peak, "defl_mm": float(np.linalg.norm(d.site_xpos[sid] - ref)) * 1000, "settled": float(np.abs(d.qvel).max()) < 1e-3})
    nom = next(x for x in res if x["scale"] == 1.0) if 1.0 in mass_perturb else res[0]
    return {"peak_nm": float(max(x["peak"].max() for x in res)), "peak_nominal_nm": float(nom["peak"].max()), "peak_by_joint": {j["name"]: float(nom["peak"][i]) for i, j in enumerate(mv)},
            "tip_deflection_mm": nom["defl_mm"], "tip_deflection_max_mm": max(x["defl_mm"] for x in res), "stable": all(x["settled"] for x in res),
            "kp": kp, "mujoco": mujoco.__version__}


# ---------------- pose case -> metrics ----------------
def analyze_pose(r: dict, case: dict, step=None, simulate: bool = True) -> dict:
    """case: {id, joints?{name: deg|mm}, payload_kg, reach_mm?, torque_limit_nm?, kp_nm_rad?}. Without joints the worst-case configuration among the
    seeded workspace samples that reach >= reach_mm is used. Returns {'metrics': {name: (value, evidence)}, 'lines', 'assumptions'}."""
    validate(r)
    props = with_payload(r, all_props(r, step), float(case.get("payload_kg", 0)))
    ws = sample_workspace(r)
    reach_max = float(ws["reach"].max()) * 1000
    target = case.get("reach_mm")
    names = ws["joints"]
    if case.get("joints"):
        q = {k: float(v) for k, v in case["joints"].items()}
        how = "given pose"
    else:
        ok = np.where(ws["reach"] * 1000 >= (target or 0) - 1e-9)[0]
        if len(ok) == 0:
            q, how = {n: 0.0 for n in names}, "no sampled configuration reaches the target"
        else:
            best, bt = None, -1.0
            for i in ok[:1500]:
                qq = {n: float(v) for n, v in zip(names, ws["Q"][i])}
                t = max(abs(v) for v in static_torques(r, props, qq).values())
                if t > bt: best, bt = qq, t
            q, how = best, f"worst-case sampled configuration with reach >= {target} mm"
    tau = static_torques(r, props, q)
    tip = tip_position(r, q)
    base = fk(r, {})["link"][_root(r)][:3, 3]
    reach_pose = float(np.linalg.norm(tip - base)) * 1000
    mx = max(abs(v) for v in tau.values())
    M = {"joint_torque_nm": (mx, "calculated"), "reach_mm": (reach_max, "calculated")}
    lines = [f"pose ({how}): " + ", ".join(f"{k}={v:.1f}" for k, v in q.items()), f"tip reach at pose {reach_pose:.1f} mm; workspace max reach {reach_max:.1f} mm ({len(ws['Q'])} seeded samples)"]
    lines += [f"joint {k}: static holding torque {v:.4g}" for k, v in tau.items()]
    lim_over = case.get("torque_limit_nm")
    over = []
    # Use the same continuous actuator rating for both the payload verdict and
    # gravity-hold margin. A motor-based joint has no explicit
    # torque_max_nm field, but it still has a usable catalogue rating.
    from .motion_metrics import joint_rating
    for j in _movable(r):
        lim = lim_over if lim_over is not None else joint_rating(j)
        if lim is not None and abs(tau[j["name"]]) > float(lim):
            over.append(j["name"])
    if lim_over is not None or any(joint_rating(j) is not None for j in _movable(r)):
        M["payload_ok"] = (0.0 if over or (target and reach_max < target) else 1.0, "calculated")
        lines.append("payload_ok = " + ("1" if M["payload_ok"][0] else f"0 (over limit: {over or 'reach shortfall'})"))
    assum = ["rigid links; static (no inertial loads) gravity torque", "link inertia: " + "; ".join(sorted({p['source'] for p in props.values()})),
             f"workspace by seeded joint sampling ({SAMPLES} random + limit corners): a lower bound on true reach", "joint friction/gearbox losses not included",
             "payload is a point mass at the tip"]
    if case.get("extra"):
        try:
            from .motion_metrics import pose_extras
            xm, xl = pose_extras(r, props, case["extra"], step)
            M.update(xm); lines += xl
            assum += ["motion extras: rigid-body Newton-Euler inverse dynamics (no friction/gearbox losses), workspace by Monte-Carlo joint sampling (resolution-dependent), Jacobian in m/rad"]
        except Exception as e:
            lines.append(f"motion extras failed: {type(e).__name__}: {e}")
    if simulate and mujoco is not None:
        try:
            s = mujoco_hold(r, props, q, float(case.get("kp_nm_rad", KP_DEFAULT)))
            M["sim_peak_joint_torque_nm"] = (s["peak_nm"], "simulated")
            M["tip_deflection_mm"] = (s["tip_deflection_max_mm"], "simulated")
            M["sim_stable"] = (1.0 if s["stable"] else 0.0, "simulated")
            lines.append(f"MuJoCo {s['mujoco']} hold (kp {s['kp']:g} N.m/rad, 2 s, mass +/-20 %) [simulated]: peak servo torque {s['peak_nm']:.4g} N.m, tip deflection {s['tip_deflection_max_mm']:.3g} mm, stable={s['stable']}")
            assum += ["MuJoCo: rigid links, tip deflection = servo compliance (torque/kp) only, not link bending", "sim parameters (dt 0.002, 2 s, damping, kp) fixed by the harness"]
        except Exception as e:
            lines.append(f"MuJoCo hold check failed: {type(e).__name__}: {e}")
    elif simulate:
        lines.append("MuJoCo not installed: static values only")
    return {"metrics": M, "lines": lines, "assumptions": assum, "torques": tau, "pose": q}


# ---------------- URDF / SDF ----------------
def _fmt(x) -> str:
    return " ".join(f"{float(v):.9g}" for v in np.atleast_1d(x))


def write_urdf(r: dict, out_dir: str | Path, step: str | Path | None = None, mesh_solids: bool = True) -> dict:
    """robot.urdf (+ meshes/<link>.stl when a STEP and per-link solids exist). Inertials are CAD-derived where the link says so."""
    validate(r)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    props = all_props(r, step)
    root = ET.Element("robot", name=r.get("name", "robot"))
    meshes = {}
    for l in r["links"]:
        p = props[l["name"]]
        el = ET.SubElement(root, "link", name=l["name"])
        ine = ET.SubElement(el, "inertial")
        ET.SubElement(ine, "origin", xyz=_fmt(p["com"]), rpy="0 0 0")
        ET.SubElement(ine, "mass", value=_fmt(p["mass"]))
        I = p["I"]
        ET.SubElement(ine, "inertia", ixx=_fmt(I[0, 0]), iyy=_fmt(I[1, 1]), izz=_fmt(I[2, 2]), ixy=_fmt(I[0, 1]), ixz=_fmt(I[0, 2]), iyz=_fmt(I[1, 2]))
        if mesh_solids and ("solid" in l or "step" in l) and (l.get("step") or step):
            try:
                from build123d import export_stl, import_step
                sh = import_step(str(l.get("step") or step))
                if "solid" in l:
                    sh = sh.solids()[int(l["solid"])]
                (out / "meshes").mkdir(exist_ok=True)
                export_stl(sh, str(out / "meshes" / f"{l['name']}.stl"))
                meshes[l["name"]] = f"meshes/{l['name']}.stl"
                for tag in ("visual", "collision"):
                    g = ET.SubElement(ET.SubElement(el, tag), "geometry")
                    ET.SubElement(g, "mesh", filename=meshes[l["name"]], scale="0.001 0.001 0.001")
            except Exception:
                pass
    for j in r.get("joints", []):
        el = ET.SubElement(root, "joint", name=j["name"], type=j.get("type", "revolute"))
        ET.SubElement(el, "parent", link=j["parent"]); ET.SubElement(el, "child", link=j["child"])
        ET.SubElement(el, "origin", xyz=_fmt(np.asarray(j.get("origin_xyz_mm", [0, 0, 0]), float) / 1000), rpy=_fmt(np.radians(j.get("origin_rpy_deg", [0, 0, 0]))))
        if j.get("type", "revolute") != "fixed":
            ET.SubElement(el, "axis", xyz=_fmt(j.get("axis", [0, 0, 1])))
            lo, hi = _limits(j)
            f = math.pi / 180 if j.get("type", "revolute") == "revolute" else 1e-3
            ET.SubElement(el, "limit", lower=_fmt(lo * f), upper=_fmt(hi * f), effort=_fmt(j.get("torque_max_nm", 0)), velocity=_fmt(float(j.get("velocity", 180)) * f))
    ET.indent(root)
    (out / "robot.urdf").write_text('<?xml version="1.0"?>\n' + ET.tostring(root, encoding="unicode") + "\n")
    return {"urdf": str(out / "robot.urdf"), "meshes": meshes, "masses_kg": {k: v["mass"] for k, v in props.items()}}


def write_sdf(r: dict, out_dir: str | Path, step=None) -> str:
    """Minimal SDF 1.7 (links with inertial, joints with axis/limits) derived from the same description."""
    validate(r)
    props = all_props(r, step)
    sdf = ET.Element("sdf", version="1.7")
    model = ET.SubElement(sdf, "model", name=r.get("name", "robot"))
    F = fk(r, {})
    for l in r["links"]:
        p = props[l["name"]]
        el = ET.SubElement(model, "link", name=l["name"])
        T = F["link"][l["name"]]
        rpy = _mat_rpy(T[:3, :3])
        ET.SubElement(el, "pose").text = _fmt(list(T[:3, 3]) + list(rpy))
        ine = ET.SubElement(el, "inertial")
        ET.SubElement(ine, "pose").text = _fmt(list(p["com"]) + [0, 0, 0])
        ET.SubElement(ine, "mass").text = _fmt(p["mass"])
        I = ET.SubElement(ine, "inertia")
        for tag, v in zip(("ixx", "iyy", "izz", "ixy", "ixz", "iyz"), (p["I"][0, 0], p["I"][1, 1], p["I"][2, 2], p["I"][0, 1], p["I"][0, 2], p["I"][1, 2])):
            ET.SubElement(I, tag).text = _fmt(v)
    for j in r.get("joints", []):
        el = ET.SubElement(model, "joint", name=j["name"], type={"revolute": "revolute", "prismatic": "prismatic", "fixed": "fixed"}[j.get("type", "revolute")])
        ET.SubElement(el, "parent").text = j["parent"]; ET.SubElement(el, "child").text = j["child"]
        if j.get("type", "revolute") != "fixed":
            ax = ET.SubElement(el, "axis"); ET.SubElement(ax, "xyz").text = _fmt(j.get("axis", [0, 0, 1]))
            f = math.pi / 180 if j.get("type", "revolute") == "revolute" else 1e-3
            lim = ET.SubElement(ax, "limit"); lo, hi = _limits(j)
            ET.SubElement(lim, "lower").text = _fmt(lo * f); ET.SubElement(lim, "upper").text = _fmt(hi * f)
            ET.SubElement(lim, "effort").text = _fmt(j.get("torque_max_nm", 0))
    ET.indent(sdf)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "robot.sdf").write_text('<?xml version="1.0"?>\n' + ET.tostring(sdf, encoding="unicode") + "\n")
    return str(out / "robot.sdf")


def _mat_rpy(R) -> list[float]:
    sy = math.hypot(R[0, 0], R[1, 0])
    if sy > 1e-9:
        return [math.atan2(R[2, 1], R[2, 2]), math.atan2(-R[2, 0], sy), math.atan2(R[1, 0], R[0, 0])]
    return [math.atan2(-R[1, 2], R[1, 1]), math.atan2(-R[2, 0], sy), 0.0]
