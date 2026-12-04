"""frame-table-v1: a 2020 T-slot extrusion workbench frame (800 x 500 x 700 mm envelope) carrying a spec-owned 15 kg load on the top rails and a 100 N
lateral push, with deflection / stress / buckling / mode limits and a mass budget. The agent chooses nodes, members, profiles and joints; supports, loads and
limits are spec-owned FrameCases. Joints between T-slot extrusions are always bracket-jointed (assumed rotational stiffness), so the frame must be braced.
Reference is hand-authored by us (4 diagonal braces, NOT a professional design). Run from the repo root: python lab/author_frame_table.py"""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from oresme.harness.rules import gate_requirements
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools import frames as fm
from oresme.tools.cad import run_cad_script
from _tighten import tighten

LAB = Path("lab"); TID = "frame-table-v1"; TD = LAB / "tasks" / TID; RD = LAB / "references" / "frametable"
TD.mkdir(parents=True, exist_ok=True); RD.mkdir(parents=True, exist_ok=True)
W, D, H, HS = 800, 500, 700, 150
nodes, members = {}, []
for i, (x, y) in enumerate([(0, 0), (W, 0), (W, D), (0, D)]):
    nodes.update({f"B{i}": [x, y, 0], f"S{i}": [x, y, HS], f"T{i}": [x, y, H]})
    members += [{"id": f"L{i}a", "a": f"B{i}", "b": f"S{i}", "profile": "2020"}, {"id": f"L{i}b", "a": f"S{i}", "b": f"T{i}", "profile": "2020"}]
for tag in "ST":
    members += [{"id": f"R{tag}{i}", "a": f"{tag}{i}", "b": f"{tag}{(i + 1) % 4}", "profile": "2020"} for i in range(4)]
members += [{"id": "D0", "a": "B0", "b": "T1", "profile": "2020"}, {"id": "D1", "a": "B3", "b": "T2", "profile": "2020"},
            {"id": "D2", "a": "B1", "b": "T2", "profile": "2020"}, {"id": "D3", "a": "B0", "b": "T3", "profile": "2020"}]
FRAME = {"nodes": nodes, "members": members, "joint_default": "bracket"}

FEET = [{"axis": "z", "side": "min", "fix": "pinned"}]
F1 = {"id": "F1", "supports": FEET, "loads": [{"axis": "z", "side": "max", "mass_kg": 15, "mode": "line"}], "self_weight": True,
      "description": "15 kg spread over the top rails, frame weight included, feet pinned"}
F2 = {"id": "F2", "supports": FEET, "loads": [{"axis": "z", "side": "max", "force": [100, 0, 0], "mode": "nodes"}], "self_weight": False,
      "description": "100 N horizontal push (+X) shared by the top nodes, feet pinned"}

dens = fm.part_densities(FRAME)
ref = run_cad_script(fm.frame_script(FRAME), Path("/tmp/ft_ref"), 2.7, part_density=dens)
REFSTEP = RD / "ref_frame.step"
shutil.copy(ref.step_path, REFSTEP)
(RD / "frame.json").write_text(json.dumps(FRAME, indent=1))
fm.write_cut_list(FRAME, RD / "cut_list.csv")
shutil.copy(ref.step_path.with_name("bom.json"), RD / "bom.json")
(RD / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (frame description + tools/frames.py solids). Not a professional design.\n")

R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
probe = {"objective": "x", "material": "Al6063-T5", "frame_cases": [F1, F2], "requirements": [R("R0", "t", "mass_g", "<=", 1e9)]}
from oresme.harness.spec import spec_from_dict
ms = {m.metric: m.value for m in measure_all(REFSTEP, spec_from_dict(probe), Path("/tmp/ft_probe"))}
keys = ["is_valid", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "frame_mass_g", "member_count", "frame_max_deflection_mm@F1", "frame_sf@F1", "frame_buckling_factor@F1",
        "frame_first_mode_hz@F1", "frame_max_deflection_mm@F2"]
print({k: (None if ms.get(k) is None else round(ms[k], 4)) for k in keys})
if "--probe" in sys.argv: sys.exit()

reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "overall length (X) at least 800 mm", "bbox_x_mm", ">=", 800.0), R("R3", "overall width (Y) at least 500 mm", "bbox_y_mm", ">=", 500.0),
        R("R4", "overall height (Z) at least 700 mm", "bbox_z_mm", ">=", 700.0),
        R("R5", "overall length (X) at most 850 mm", "bbox_x_mm", "<=", 850.0), R("R6", "overall width (Y) at most 550 mm", "bbox_y_mm", "<=", 550.0),
        R("R7", "overall height (Z) at most 730 mm", "bbox_z_mm", "<=", 730.0),
        R("R8", "worst displacement under the 15 kg load (F1) at most (mm)", "frame_max_deflection_mm@F1", "<=", 1.0),
        R("R9", "safety factor on yield under the 15 kg load at least", "frame_sf@F1", ">=", 3.0),
        R("R10", "column buckling factor under the 15 kg load at least", "frame_buckling_factor@F1", ">=", 5.0),
        R("R11", "first natural frequency with the 15 kg load as lumped mass at least (Hz)", "frame_first_mode_hz@F1", ">=", 20.0),
        R("R12", "worst displacement under the 100 N sideways push (F2) at most (mm)", "frame_max_deflection_mm@F2", "<=", 0.5),
        R("R13", "frame mass at most 1.15x the reference (g)", "frame_mass_g", "<=", ms["frame_mass_g"] * 1.15)]
spec = {"objective": ("Design a workbench frame from 2020 T-slot aluminium extrusion (or a heavier T-slot series if you can afford the mass) as a STRUCTURAL FRAME: call set_frame with nodes (centre lines, mm; X length, Y width, Z up), "
                      "members and joints, check it with frame_check F1 and frame_check F2, call build for the solids (BOM and cut list are produced from it), then finish. The overall envelope must be 800-850 x 500-550 x 700-730 mm "
                      "(it includes the profile width). The harness fixes the supports (all nodes on the lowest plane are pinned feet) and two load cases: F1 = 15 kg spread over the top rails plus the frame's own weight; "
                      "F2 = a 100 N horizontal push in +X shared by the top nodes. T-slot members that are not continuous at a node are always connected through corner brackets whose rotational stiffness is an assumed catalogue value, so an "
                      "unbraced frame is soft: brace it. Mass is limited."),
        "material": "Al6063-T5", "frame_note": "Z up; floor at z = 0. Nodes are member centre lines.", "frame_cases": [F1, F2], "requirements": reqs}
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": ("Reference is hand-authored by us (4 diagonal braces). CAVEATS: section properties are typical catalogue values (assumed), bracket stiffness is an assumed value, joints are idealised, "
                          "analysis is linear beam theory (no local buckling, no connection capacity, no fatigue); results are SIMULATED. A 'rigid' request on a T-slot member is treated as a bracket joint."),
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in ms.items() if k.startswith("frame_") or k.startswith("bbox") or k == "member_count"}, "slack": "mass x1.15"},
        "reference": {"id": "frametable-ref", "name": "hand-authored braced workbench frame", "urls": [], "files": ["frametable/ref_frame.step"]}, "spec": spec}
(TD / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms2 = measure_all(REFSTEP, t.spec, Path("/tmp/ft_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms2)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
if rep.all_pass:
    tighten(LAB, TID, REFSTEP, {"R8": float(f"{ms['frame_max_deflection_mm@F1'] * 1.12:.6g}"), "R13": float(f"{ms['frame_mass_g'] * 1.05:.6g}"), "R11": 30.0}, Path("/tmp/ft_t"))
