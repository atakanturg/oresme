"""`oresme export`: write a project in the interchange formats other CAD/EDA programs import.

Mechanical -> STEP (Fusion 360, SolidWorks, Onshape, Inventor, Creo, NX, CATIA, FreeCAD), IGES, BREP, STL/3MF (slicers, Fusion),
GLB (Blender, viewers), DXF (laser/CNC profile), SVG. Electronics -> KiCad project (native), schematic PDF/SVG, BOM CSV and
netlists for Altium/OrCAD/PADS/Allegro/CADSTAR/SPICE. Failures are reported per format, never hidden."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .tools.kicad import KICAD_CLI
from .tools.pcb import export_manufacturing

WORKER = Path(__file__).parent / "tools" / "_export_worker.py"

TARGETS_MECH = {
    "Fusion 360": "Upload > Open, or Insert > Insert into Current Design with the .step (solids and holes survive). Use .3mf for print.",
    "SolidWorks": "File > Open > .step (or .iges). Arrives as a solid body, not a feature tree.",
    "Onshape": "Create > Import the .step. No neutral format carries parametric history.",
    "Inventor / Creo / NX / CATIA": "Open or import the STEP.",
    "FreeCAD": "File > Open the .step; `oresme new` also writes a native design.FCStd.",
    "Slicers (Cura, PrusaSlicer, Bambu)": "Open the .3mf (preferred) or .stl.",
    "Blender / viewers": "Import the .glb (glTF 2.0).",
    "Laser / waterjet / CNC": "The .dxf is a plan-view profile in mm.",
    "ROS / RViz / Gazebo / MuJoCo (only if robot.json exists)": "robot.urdf (+ meshes/*.stl) and robot.sdf: masses/inertia from the CAD, joint limits as given; no controllers or ROS launch files.",
}
TARGETS_ELEC = {
    "KiCad": "Open the .kicad_pro (native, editable).",
    "Altium Designer": "File > Import Wizard > KiCad project, or import the PADS/OrCAD netlist.",
    "OrCAD / Allegro / PADS / CADSTAR": "Import netlist_orcad.net, netlist_allegro.net, netlist_pads.asc or netlist_cadstar.frp.",
    "LTspice / ngspice / Qucs": "Open netlist.cir (generated from the same schematic that passed ERC).",
    "PCB fabs / CAM (only if a layout exists)": "gerbers/ (Gerber + Excellon drill) and board.step (3-D). Unreviewed: DRC with default rules is not a fab sign-off.",
    "Anyone": "schematic.pdf, svg/, bom.csv.",
}


def _run_cli(args: list[str], timeout: int = 120) -> tuple[bool, str]:
    try:
        r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode == 0, (r.stderr or r.stdout)[-200:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def export_mechanical(project: Path, out: Path) -> dict:
    params = project / "params.json"
    p = params.read_text() if params.exists() else "{}"
    st_file = project / ".oresme" / "state.json"
    fixtures = (json.loads(st_file.read_text()).get("fixtures") or []) if st_file.exists() else []
    fixtures = [{**f, "step": str((project / f["step"]).resolve())} for f in fixtures]
    r = subprocess.run([sys.executable, str(WORKER), str(project / "design.py"), str(out), "model", p, json.dumps(fixtures)],
                       capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"all": {"error": (r.stderr or "no output")[-300:]}}
    stl = out / "model.stl"
    if stl.exists():       # renders are a viewing aid, produced in a child process because VTK may crash
        try:
            mj = project / "materials.json"
            args = [str(stl), str(out / "preview"), str(out / "model.step") if (out / "model.step").exists() else "", str(mj) if mj.exists() else ""]
            if not args[2]:
                args = args[:2]
            elif not args[3]:
                args = args[:3]
            subprocess.run([sys.executable, str(WORKER.with_name("preview.py")), *args], capture_output=True, timeout=240, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        missing_previews = [v for v in ("iso", "side", "cut") if not (out / f"preview_{v}.png").exists()]
        if missing_previews:
            try:
                subprocess.run([sys.executable, str(WORKER.with_name("preview_fallback.py")),
                                str(stl), str(out / "preview"), ",".join(missing_previews)],
                               capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if (project / "parts.json").exists():     # sidecar must sit next to model.step BEFORE the GLB is built: part names are matched by centre of mass (else identical motors collapse to one STEP label)
            (out / "parts.json").write_text((project / "parts.json").read_text())
        if (out / "model.step").exists():     # coloured PBR GLB with part names replaces the plain one from the worker; the plain one is kept on failure
            try:
                g = subprocess.run([sys.executable, "-m", "oresme.tools.scene", str(out / "model.step"),
                                    str(project / "materials.json") if (project / "materials.json").exists() else "-", str(out / "model_pbr.glb")],
                                   capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
                if g.returncode == 0 and (out / "model_pbr.glb").exists():
                    (out / "model_pbr.glb").replace(out / "model.glb")
            except (OSError, subprocess.TimeoutExpired):
                pass
        if (out / "mech.json").exists() and (out / "model.glb").exists():      # warn when a part sits far from the joint it is bound to (misplaced part / wrong link)
            try:
                from oresme.tools.joints import glb_part_bboxes, joint_origin_far
                far = joint_origin_far(json.loads((out / "mech.json").read_text()), glb_part_bboxes(out / "model.glb"))
                if far:
                    res["joint_origin_warning"] = f"WARNING: {len(far)} part(s) far from their joint axis: " + "; ".join(far[:5])
            except Exception:
                pass
        try:   # print-ready outputs (oriented 3MF/STL, gcode if a slicer exists, PRINT.md); only successes are listed
            from oresme.tools.print3d import export_print
            step = out / "model.step"
            if step.exists():
                pr = export_print(project, out, step)
                res.update(pr["files"])
        except Exception as e:
            res["PRINT.md"] = {"error": f"{type(e).__name__}: {e}"[:200]}
        try:   # DFM report for a non-print process (MFG.md; flat_pattern.dxf for sheet metal); nothing is written for print/unknown projects
            if (out / "model.step").exists():
                from oresme.tools.mfg import export_mfg
                res.update(export_mfg(project, out, out / "model.step"))
        except Exception as e:
            res["MFG.md"] = {"error": f"{type(e).__name__}: {e}"[:200]}
        if (project / "materials.json").exists() and (out / "model.step").exists():    # per-part materials: named, coloured multi-object 3MF + AMF
            try:
                sp = project / "parts.json"
                if sp.exists():
                    (out / "parts.json").write_text(sp.read_text())
                mm = subprocess.run([sys.executable, "-m", "oresme.tools.multimat", str(out / "model.step"), str(project / "materials.json"), str(out)],
                                    capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
                res.update(json.loads(mm.stdout.strip().splitlines()[-1]) if mm.returncode == 0 else {"model_multimaterial.3mf": {"error": mm.stderr[-200:]}})
            except Exception as e:
                res["model_multimaterial.3mf"] = {"error": f"{type(e).__name__}: {e}"[:200]}
        for v in ("iso", "side", "cut", "exploded"):
            if (out / f"preview_{v}.png").exists():
                res[f"preview_{v}.png"] = f"preview_{v}.png"
            elif v in ("iso", "side", "cut"):
                res[f"preview_{v}.png"] = {"error": "render failed"}
    if (project / "materials.json").exists():
        (out / "materials.json").write_text((project / "materials.json").read_text())      # lets the motion render reuse the part colours
    if (out / "mech.json").exists() and (out / "model.step").exists():     # declared mechanism (written by the export worker): animation + URDF
        mech = json.loads((out / "mech.json").read_text())
        try:
            r2 = subprocess.run([sys.executable, str(WORKER.with_name("_motion_anim.py")), str(out / "model.step"), str(out / "mech.json"), str(out / "motion.gif")],
                                capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL)
            res["motion.gif"] = "motion.gif" if (out / "motion.gif").exists() else {"error": (r2.stderr or "render failed")[-200:]}
            if (out / "motion_strip.png").exists():
                res["motion_strip.png"] = "motion_strip.png"
        except (OSError, subprocess.TimeoutExpired) as e:
            res["motion.gif"] = {"error": str(e)[:200]}
        try:
            from oresme.tools import mechanism as mc
            mc.write_urdf(mech, mc.load_links(out / "model.step"), out)
            res["mechanism.urdf"] = "mechanism.urdf"
        except Exception as e:
            res["mechanism.urdf"] = {"error": f"{type(e).__name__}: {e}"[:200]}
    if (project / "robot.json").exists():     # mechatronic project: kinematic description -> URDF (+ per-link STL meshes) and SDF
        try:
            from oresme.tools.robot import write_sdf, write_urdf
            rb = json.loads((project / "robot.json").read_text())
            step = out / "model.step"
            for l in rb.get("links", []):
                if "solid" in l or "step" in l:
                    l.setdefault("density_g_cm3", 1.24)
            wr = write_urdf(rb, out, step if step.exists() else None)
            write_sdf(rb, out, step if step.exists() else None)
            res["robot.urdf"] = "robot.urdf"
            res["robot.sdf"] = "robot.sdf"
            if wr["meshes"]:
                res["meshes/"] = "meshes/"
        except Exception as e:
            res["robot.urdf"] = {"error": f"{type(e).__name__}: {e}"[:200]}
    return res


def export_electronics(project: Path, out: Path, base: str) -> dict:
    sch = str(project / f"{base}.kicad_sch")
    res: dict = {}
    nets = {"netlist.cir": "spice", "netlist_kicad.xml": "kicadxml", "netlist_orcad.net": "orcadpcb2",
            "netlist_allegro.net": "allegro", "netlist_pads.asc": "pads", "netlist_cadstar.frp": "cadstar"}
    jobs = {"schematic.pdf": ["sch", "export", "pdf", "-o", str(out / "schematic.pdf"), sch]}
    for name, fmt in nets.items():
        jobs[name] = ["sch", "export", "netlist", "--format", fmt, "-o", str(out / name), sch]
    jobs["bom.csv"] = ["sch", "export", "bom", "-o", str(out / "bom.csv"), "--fields", "Reference,Value,Footprint,${QUANTITY}",
                       "--group-by", "Value", "--ref-range-delimiter", "", sch]
    (out / "svg").mkdir(exist_ok=True)
    jobs["svg"] = ["sch", "export", "svg", "-o", str(out / "svg"), sch]
    for name, args in jobs.items():
        ok, msg = _run_cli(args)
        res[name] = name if ok and (out / name).exists() else {"error": msg.strip() or "no output"}
    pcb = project / f"{base}.kicad_pcb"
    if pcb.exists():
        res.update(export_manufacturing(pcb, out))
        for name, extra in (("board_top.png", ["--side", "top"]), ("board_iso.png", ["--side", "top", "--rotate", "'-45,0,30'"])):
            ok, msg = _run_cli(["pcb", "render", "--width", "1100", "--height", "800", "--quality", "basic", "-o", str(out / name),
                                *extra, str(pcb)])
            res[name] = name if ok and (out / name).exists() else {"error": msg.strip() or "render failed"}
    return res


def export_project(project: Path, out: Path | None = None) -> dict:
    st_file = project / ".oresme" / "state.json"
    st = json.loads(st_file.read_text()) if st_file.exists() else {}
    dis = st.get("discipline") or ("mechanical" if (project / "design.py").exists() else "electronics")
    out = out or project / "export"
    out.mkdir(parents=True, exist_ok=True)
    if dis == "mechanical":
        res, targets = export_mechanical(project, out), TARGETS_MECH
    else:
        base = st.get("basename") or next(project.glob("*.kicad_sch")).stem
        res, targets = export_electronics(project, out, base), TARGETS_ELEC
        for f in project.glob(f"{base}.kicad_*"):
            (out / f.name).write_bytes(f.read_bytes())
    lines = [f"# Export of {project.name}", "", "| Format | Result |", "|---|---|"]
    lines += [f"| {k} | {v if isinstance(v, str) else 'FAILED: ' + v.get('error', '?')} |" for k, v in res.items()]
    lines += ["", "## Where to import", ""] + [f"- **{n}**: {how}" for n, how in targets.items()]
    lines += ["", "Neutral formats carry geometry/connectivity only - not feature history, constraints or simulation setup.",
              "Verification results live in REPORT.md, not in these files."]
    (out / "EXPORTS.md").write_text("\n".join(lines) + "\n")
    return {"dir": str(out), "discipline": dis, "files": res}
