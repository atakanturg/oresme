import json
from pathlib import Path
import trimesh
from oresme.harness.spec import spec_from_dict
from oresme.lab.pipeline import measure_all
from oresme.tools.dfm import slice_holes

LAB = Path("lab"); ref = LAB / "references/M2/raspberrypi_bracket/raspberrypi_bracket.stl"
mesh = trimesh.load_mesh(ref)
holes = slice_holes(mesh)
feats = [{"id": f"H{i+1}", "x": h[0], "y": h[1], "d": round(h[2], 2), "tol": 0.3, "axis": "z"} for i, h in enumerate(holes)]
LC = {"id": "LC1", "description": "Base plate fixed to its mounting surface; 20 N sideways (+X) connector-insertion force on the board posts",
      "fixed": [{"axis": "z", "side": "min", "tol": 0.3}],
      "loads": [{"axis": "z", "side": "max", "tol": 0.3, "force": [20, 0, 0]}]}
probe = {"objective": "x", "material": "ABS", "fea_mesh_size": 2.5, "features": feats, "load_cases": [LC],
         "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}]}
ms = {m.metric: m.value for m in measure_all(ref, spec_from_dict(probe), Path("/tmp/rpi"))}
keys = ["wall_thickness_p05_mm","bbox_x_mm","bbox_y_mm","bbox_z_mm","mass_g","wall_thickness_p05_mm","deflection_mm@LC1","max_von_mises_mpa@LC1","safety_factor@LC1","fea_deflection_change_pct@LC1","through_holes_z"] + [f"feature_{f['id']}" for f in feats]
print({k: round(ms[k], 3) for k in keys})
R = lambda i, t, m, c, v, tol=0: {"id": i, "text": t, "metric": m, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1","valid solid","is_valid","==",1), R("R2","single solid","solid_count","==",1),
        R("R3","length X spans the envelope","bbox_x_mm","==",ms["bbox_x_mm"],0.5), R("R4","width Y spans the envelope","bbox_y_mm","==",ms["bbox_y_mm"],0.5),
        R("R5","height Z spans the envelope","bbox_z_mm","==",ms["bbox_z_mm"],0.5)]
reqs += [R(f"R{6+i}", f"mounting hole {f['id']}: {f['d']} mm through-hole at ({f['x']}, {f['y']}) mm from the corner", f"feature_{f['id']}", "==", 1) for i, f in enumerate(feats)]
n = len(reqs)
reqs += [R(f"R{n+1}","mass no more than the professional design","mass_g","<=",ms["mass_g"]*1.01),
         R(f"R{n+2}","post deflection under the insertion force no worse than the professional design","deflection_mm@LC1","<=",ms["deflection_mm@LC1"]*1.02)]
bx, by, bz = ms["bbox_x_mm"], ms["bbox_y_mm"], ms["bbox_z_mm"]
spec = {"objective": (f"Design a single-piece printed ABS mounting plate for a small circuit board. Envelope about {bx:.0f} x {by:.0f} x {bz:.0f} mm (X x Y x Z; Z up and the print bed). "
        "It has a fixed screw-hole interface for the board (listed in the requirements; positions measured from the plate's min-X/min-Y corner). "
        "The board screws onto the four posts that rise from the plate (the hole interface); the plate underside is fixed to its mounting surface. Plugging a cable into the board pushes sideways on the posts with 20 N along +X. Match or beat the stiffness and mass targets."),
        "material": "ABS", "fea_mesh_size": 2.5, "frame_note": "X,Y in the plate plane, Z up. Hole positions are measured from the min-X/min-Y corner of the part; the top face is at max Z.",
        "features": feats, "requirements": reqs, "load_cases": [LC]}
task = {"id": "rpi-plate-interface-v2", "discipline": "mechanical", "version": 2, "contamination_risk": "medium",
        "fairness_note": "Interface (hole pattern) is the professional part's real mounting interface; the load case is a physically reasonable connector-insertion case that the professional part was not specifically optimised for.",
        "derivation": {"reference_metrics": {k: round(ms[k], 4) for k in keys}, "slack": "mass +1%, deflection +2% (fTetWild meshes vary ~0.6% run to run; the reference mesh is now cached)", "v2_note": "v1 rounded tiny targets to 3 decimals and the reference failed its own deflection requirement; v1 results are void"},
        "reference": {"id": "M2-raspberrypi_bracket", "name": "Voron 2.4 Raspberry Pi bracket", "urls": ["https://github.com/VoronDesign/Voron-2"], "files": ["M2/raspberrypi_bracket/raspberrypi_bracket.stl"]},
        "spec": spec}
d = LAB / "tasks" / task["id"]; d.mkdir(parents=True, exist_ok=True); (d / "task.json").write_text(json.dumps(task, indent=1))
