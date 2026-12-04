#!/usr/bin/env python3
"""Organic humanoid: same joints / actuators / mates / sole as ../unified, printed parts replaced by organic hollow skins + frames (dress.py).
    .venv/bin/python lab/projects/humanoid/organic/build_organic.py [--quick]
Stages: organic assembly + interference, actuator-margin re-check with the new masses, exports (STEP/URDF/MJCF/BOM/mass/coloured GLB),
MuJoCo studies (standing, weight shift, march, walk, step envelope, pushes), print-bed analysis.  Writes sim/results.json."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[3] / "src"))
import build_unified as BU  # noqa: E402  (module-level setup only: dirs + constants; main() not run)
import export as EX  # noqa: E402
import props as PR  # noqa: E402
import sim as S  # noqa: E402
import sizing as SZ  # noqa: E402
from oresme.tools import organic as OG  # noqa: E402

WORK, EXP, SIMD = BU.WORK, BU.EXP, BU.SIMD
UNI = HERE.parent / "unified"
log = BU.log
R = BU.R

# two-tone scheme: warm "skin" shells, graphite pelvis / feet / joint housings, dark metallic actuators, coloured electronics
COLORS = {"act_*": "#23272e", "neck*": "#5b6878", "*_hipyaw_link*": "#5b6878", "*_hiproll_link*": "#5b6878", "*_ankle_link*": "#5b6878", "*_shoulder_link*": "#e0c6ad",
          "*_foot*": "#3b4656", "head": "#ecd3bd", "head_*": "#ecd3bd", "pelvis*": "#3b4656", "torso*": "#e3cdb8", "*_thigh*": "#e3cdb8", "*_shank*": "#e3cdb8",
          "*_uarm*": "#e3cdb8", "*_farm*": "#ecd3bd", "battery": "#f2b134", "controller": "#4aa564", "head_electronics": "#4aa564"}
FINISH = {"act_*": [0.85, 0.35], "*": [0.0, 0.5], "head": [0.0, 0.38], "*_foot": [0.0, 0.6]}


def write_materials(path):
    Path(path).write_text(json.dumps({"default": "PETG", "colors": COLORS, "finish": {"*_thigh": [0.0, 0.42], "*_shank": [0.0, 0.42], "torso*": [0.0, 0.42], "act_*": [0.85, 0.35]}}, indent=1))


def write_cad(U, out):
    """STEP with ONE labelled child per solid (extra solids of a multi-solid part get _1, _2 ...) so colours / names survive import"""
    from build123d import Compound, export_step
    kids = []
    for k, sh in U["shapes"].items():
        for i, q in enumerate(sh.solids()):
            q.label = k if i == 0 else f"{k}_{i}"
            kids.append(q)
    export_step(Compound(children=kids, label="humanoid_organic"), str(Path(out) / "humanoid_unified.step"))
    # exploded-view vectors: shells spread vertically, actuators pulled out sideways, electronics forward
    ex = {}
    for k, sh in U["shapes"].items():
        b = sh.bounding_box()
        c = np.array([(b.min.X + b.max.X) / 2, (b.min.Y + b.max.Y) / 2, (b.min.Z + b.max.Z) / 2])
        side = 1.0 if c[1] >= 0 else -1.0
        v = np.array([0.0, 0.0, 0.18 * (c[2] - 100.0)])
        if k.startswith("act_"):
            v += np.array([0.0, side * 95.0 if abs(c[1]) > 20 else 0.0, 0.0]) + (np.array([0, 0, 40.0]) if k == "act_neck_yaw" else 0)
        elif k in ("battery", "controller", "head_electronics"):
            v += np.array([110.0, side * 30.0, 0.0])
        else:
            v += np.array([0.0, side * 28.0 if abs(c[1]) > 20 else 0.0, 0.0])
        ex[k] = v.tolist()
        for i in range(1, len(sh.solids())):
            ex[f"{k}_{i}"] = v.tolist()
    (Path(out) / "explode.json").write_text(json.dumps(ex))


def organic_assemble(P, acts):
    t = time.time()
    U = PR.assemble(P=P, acts=acts, organic=True)
    log(f"organic assembly {time.time() - t:.0f}s mass {U['mass']:.3f} kg clashes {U['clash']}")
    return U


def split_torso(U):
    """torso wider than a 220 mm bed (~223 mm): cut it at the sagittal plane into two printable halves (same kinematic link)."""
    sh, parts = U["shapes"], U["parts"]
    lo, hi = OG.split_plane(sh["torso"], "y", 0.0)
    return lo, hi


def main():
    res = json.loads((UNI / "sim" / "results.json").read_text())
    choice = res["sizing"]["choice_by_role"]
    names = [j["name"] for j in PR.assemble(P=BU.FINAL_GEOM)["robot"]["joints"]]
    acts = SZ.expand(choice, names)
    U = organic_assemble(BU.FINAL_GEOM, acts)
    R["assembly"] = dict(parts=len(U["shapes"]), clashes_over_0p5mm3=U["clash"], mates=len(U["asm"].mates))
    R["mass"] = dict(total_kg=U["mass"], com_pelvis_frame_m=U["com"], links_g={k: v["mass"] * 1000 for k, v in U["links"].items()})
    g = {}
    for k, p in U["parts"].items():
        key = "actuators" if k.startswith("act_") else ("electronics (assumed lumps)" if k in U["meta"]["items"] else "printed shells+frames (PETG)")
        g[key] = g.get(key, 0) + p["mass"] * 1000
    R["mass"]["by_group_g"] = g
    R["unified_reference"] = dict(mass_kg=res["mass_final"]["total_kg"], com_m=res["mass_final"]["com_pelvis_frame_m"], by_group_g=res["mass_final"]["by_group_g"],
                                  simulation={k: res["simulation"][k].get("stands", res["simulation"][k].get("verdict")) for k in ("stand_straight", "stand_ready_knee30", "walk")})
    BU.save()
    # ---- actuator margins with the new masses (same actuators; does any joint now fail the margin test?)
    arm, xcheck = SZ.arm_neck_cases(U)
    leg, runs = SZ.leg_cases(U, WORK / "w", BU.GAIT)
    req = {}
    for src in (arm, leg):
        for k, v in src.items():
            if v["peak"] <= 0:
                continue
            if k not in req:
                req[k] = dict(v, tau=list(v["tau"]), w=list(v["w"]))
            else:
                r_ = req[k]
                r_["tau"] += v["tau"]; r_["w"] += v["w"]; r_["rms"] = max(r_["rms"], v["rms"])
                if v["peak"] > r_["peak"]:
                    r_["peak"], r_["case"] = v["peak"], v["case"]
    table, new_choice, unmet = SZ.select(req, at_least=None)
    R["sizing_recheck"] = dict(choice_unified=choice, choice_organic_would_select=new_choice, unmet=list(unmet), same_choice=new_choice == choice)
    log("sizing re-check: same choice", new_choice == choice, "unmet", list(unmet))
    BU.save()
    # ---- exports
    H = S.Humanoid(U, WORK / "w")
    write_cad(U, EXP); EX.write_urdf(U, H, EXP); EX.write_mjcf(H, EXP); EX.write_bom_and_mass(U, EXP)
    (EXP / "mate_report.txt").write_text(U["rep"].render())
    write_materials(EXP / "materials.json")
    subprocess.run([sys.executable, "-m", "oresme.tools.scene", str(EXP / "humanoid_unified.step"), str(EXP / "materials.json"), str(EXP / "humanoid_organic_coloured.glb")],
                   env={**__import__("os").environ, "PYTHONPATH": str(HERE.parents[3] / "src")}, check=False)
    log("exports written")
    # ---- simulation
    out, Hs = BU.study_runs(U, acts)
    out.pop("_walk_objs")
    R["simulation"] = out
    BU.save()
    R["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    BU.save()
    log("done")


if __name__ == "__main__":
    main()
