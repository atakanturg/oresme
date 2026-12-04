"""Solve the mate assembly, then derive kinematics + CAD mass properties (per part material, actuators with datasheet mass)."""
from __future__ import annotations

import json

import numpy as np
from build123d import CenterOf

import model as M

MATERIALS = {   # g/cm3. PETG 1.27 is a typical datasheet value (UNVERIFIED for any specific filament); the print is modelled as 100 % solid walls.
    "PETG": 1.27,
}
ACT_DB = {a["id"]: a for a in json.loads((M.HERE / "actuators.json").read_text())["actuators"]}


def part_props(shape, density_g_cm3):
    rho = density_g_cm3 * 1e-6                                  # kg/mm3
    vol = float(shape.volume)
    com = np.array(list(shape.center(CenterOf.MASS)), float)    # mm
    I = np.array(shape.matrix_of_inertia, float) * rho * 1e-6   # kg m2 about COM, world axes
    return dict(mass=vol * rho, vol_mm3=vol, com=com, I=I)


def assemble(P=None, acts=None, organic=False, verbose=False):
    asm, meta = M.build(P, acts)
    rep = asm.solve()
    assert rep.converged and rep.residual_max < 1e-6, rep.render()
    asm.apply(rep)
    J = meta["joints"]
    shapes = {it["label"]: it["shape"] for it in asm.items}
    # rotations must stay identity (zero pose); joint origin = translation of the actuator (modelled with its front-face centre at the origin)
    for k, v in rep.poses.items():
        assert np.linalg.norm(v[:3]) < 1e-6, f"{k} rotated {v[:3]}"
    origin = {"base": np.zeros(3)}
    for j in J:
        origin[j.child] = np.array(rep.poses[f"act_{j.name}"][3:], float)
    lop = M.link_of_part(J)
    dress_meta = None
    if organic:      # replace the boxy printed parts by organic hollow skins in the same world frame (see dress.py); actuators / items unchanged
        import dress as DR
        U0 = dict(shapes=shapes, parts={k: dict(link=v) for k, v in lop.items()}, meta=meta, origin=origin)
        import json as _j
        from pathlib import Path as _P
        cache = M.HERE / "build" / "dressed_v3"
        ctx = DR.Ctx(U0)                      # also re-lays out the electronics lumps inside U0["shapes"]
        if (cache / "manifest.json").exists():
            from build123d import import_brep
            man = _j.loads((cache / "manifest.json").read_text())
            new = {}
            for k in man["parts"]:
                new[k] = import_brep(str(cache / f"{k}.brep"))
                new[k].label = k
            link, dress_meta = man["link"], None
        else:
            from build123d import export_brep
            new, link, outs, dress_meta = DR.dress(ctx, verbose=verbose)
            cache.mkdir(parents=True, exist_ok=True)
            for k, v in new.items():
                export_brep(v, str(cache / f"{k}.brep"))
            (cache / "manifest.json").write_text(_j.dumps(dict(parts=list(new), link=link)))
        def _meshable(sh):
            try:
                v, t = sh.tessellate(0.3, 0.5)
                return len(t) > 0
            except Exception:
                return False
        for k in list(new):          # a few booleans leave a face OCC cannot triangulate: heal, else mirror the (symmetric) counterpart
            if _meshable(new[k]):
                continue
            ok = False
            for fn in (lambda q: q.fix(), lambda q: q.clean(), lambda q: q.clean().fix()):
                try:
                    h = fn(new[k])
                    if h is not None and h.is_valid and _meshable(h):
                        new[k], ok = h, True
                        break
                except Exception:
                    pass
            if not ok and k.split("_")[0] in ("left", "right"):
                other = ("right_" if k.startswith("left_") else "left_") + k.split("_", 1)[1]
                if other in new and _meshable(new[other]):
                    from build123d import Plane
                    new[k] = new[other].mirror(Plane.XZ)
                    new[k].label = k
                    print("mirrored", k, "from", other, flush=True)
        shapes = {**{k: v for k, v in shapes.items() if k.startswith("act_") or k in meta["items"]}, **new}
        lop = {**{k: v for k, v in lop.items() if k.startswith("act_") or k in meta["items"]}, **link}
    # ---- per part properties
    parts = {}
    for lab, sh in shapes.items():
        if lab.startswith("act_"):
            jn = lab[4:]
            a = ACT_DB[next(j for j in J if j.name == jn).act]
            rho = a["mass_kg"] * 1000 / (float(sh.volume) / 1000)       # g/cm3 so that the envelope mass equals the datasheet mass
            mat = f"actuator {a['id']} (envelope density set to datasheet mass)"
        elif lab in meta["items"]:
            it = meta["items"][lab]
            rho = it["mass_g"] / (float(sh.volume) / 1000)
            mat = it["note"]
        else:
            rho, mat = MATERIALS["PETG"], "PETG (assumed 1.27 g/cm3, solid walls)"
        pp = part_props(sh, rho)
        pp.update(material=mat, density=rho, link=lop[lab])
        parts[lab] = pp
    # ---- per link: aggregate about the link COM, in the link frame (origin at the joint, world-aligned axes)
    links = {}
    for ln in ["base"] + [j.child for j in J]:
        ps = [p for p in parts.values() if p["link"] == ln]
        m = sum(p["mass"] for p in ps)
        c = sum(p["mass"] * p["com"] for p in ps) / m
        I = np.zeros((3, 3))
        for p in ps:
            r = p["com"] - c
            I += p["I"] + p["mass"] * (r @ r * np.eye(3) - np.outer(r, r)) * 1e-6
        links[ln] = dict(mass=m, com_world=c, com=(c - origin[ln]) / 1000, I=I, origin=origin[ln], parts=[k for k, p in parts.items() if p["link"] == ln])
    # ---- robot description in the oresme.tools.robot convention (mm / deg, canonical +x/+y/+z axes, zero pose)
    joints = []
    for j in J:
        ax = j.a * (1 if j.a[np.nonzero(j.a)[0][0]] > 0 else -1)
        a_ = ACT_DB[j.act]
        par = j.parent
        joints.append(dict(name=j.name, type="revolute", parent=par, child=j.child, origin_xyz_mm=[float(x) for x in (origin[j.child] - origin[par])],
                           axis=[float(x) for x in ax], lower=float(j.lower), upper=float(j.upper), velocity=float(a_["no_load_rpm"] * 6.0),
                           torque_max_nm=float(a_["stall_torque_nm"]), motor=j.act, role=j.role, horn_dir=[float(x) for x in j.a], sign=float(np.dot(ax, j.a))))
    robot = dict(name="oresme_humanoid_unified", units={"length": "mm", "revolute_position": "deg", "mass": "g"},
                 links=[dict(name=k, mass_g=v["mass"] * 1000, length_mm=0.0) for k, v in links.items()], joints=joints,
                 tip=dict(link="left_foot", xyz_mm=[0, 0, 0]))
    props = {k: dict(mass=v["mass"], com=v["com"], I=v["I"], source="CAD (mate-solved assembly, per-part material/actuator mass)") for k, v in links.items()}
    tot = sum(v["mass"] for v in links.values())
    com = sum(v["mass"] * v["com_world"] for v in links.values()) / tot
    import itertools
    bbs = {l: s.bounding_box() for l, s in shapes.items()}
    clash = []
    for (la, sa), (lb, sb) in itertools.combinations(shapes.items(), 2):
        A_, B_ = bbs[la], bbs[lb]
        if A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z:
            continue
        try:
            v = float((sa & sb).volume)
        except Exception:
            v = -1.0
        if v > 0.5:
            clash.append((la, lb, round(v, 2)))
    return dict(dress_meta=dress_meta, clash=clash, asm=asm, meta=meta, rep=rep, shapes=shapes, parts=parts, links=links, robot=robot, props=props, origin=origin, mass=tot, com=com / 1000)


if __name__ == "__main__":
    U = assemble()
    print(U["rep"].render().split("\n")[0])
    print("total mass %.3f kg, COM (m) %s" % (U["mass"], np.round(U["com"], 4)))
    for k, v in U["links"].items():
        print(f"{k:22s} {v['mass']*1000:7.1f} g  com_local(mm) {np.round(v['com']*1000,1)}")
    print("masses by group (g):")
    g = {}
    for k, p in U["parts"].items():
        key = "actuators" if k.startswith("act_") else ("electronics" if k in U["meta"]["items"] else "printed structure")
        g[key] = g.get(key, 0) + p["mass"] * 1000
    print({k: round(v, 1) for k, v in g.items()})
