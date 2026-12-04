"""enclosure-fit-v1: design a two-part enclosure around a harness-owned PCB (STEP fixture). Reference is hand-authored by us
(NOT a professional design); the task measures fit, not strength."""
import json, shutil
from pathlib import Path
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script

LAB = Path("lab"); TID = "enclosure-fit-v1"
REF = """from build123d import *
x0, x1, y0, y1 = 25.0, 66.5, -54.75, -25.0
c = 1.0; w = 2.0; fl = 3.0
ix0, ix1, iy0, iy1 = x0 - c, x1 + c, y0 - c, y1 + c
cx, cy = (ix0 + ix1) / 2, (iy0 + iy1) / 2
IW, IL = ix1 - ix0, iy1 - iy0
zf = -fl                       # inside floor
outer = Pos(cx, cy, (zf - w + 5) / 2) * Box(IW + 2 * w, IL + 2 * w, 5 - (zf - w))
cav = Pos(cx, cy, (zf + 5) / 2 + 0.5) * Box(IW, IL, 5 - zf + 1)
base = outer - cav
for sx in (x0 + 2, x1 - 2):
    for sy in (y0 + 2, y1 - 2):
        base += Pos(sx, sy, (zf + 0) / 2) * Box(4, 4, 0 - zf)
base.label = "base"
top_z = 12.0
lid_plate = Pos(cx, cy, top_z + w / 2) * Box(IW + 2 * w, IL + 2 * w, w)
skirt = Pos(cx, cy, (5 + top_z) / 2) * (Box(IW + 2 * w, IL + 2 * w, top_z - 5) - Box(IW, IL, top_z - 5 + 1))
lid = lid_plate + skirt
lid.label = "lid"
result = Compound(children=[base, lid])
"""
FX = [{"name": "board", "step": "board.step", "pos": [0, 0, 0]}]
fxabs = [{**f, "step": str((LAB / "tasks" / TID / f["step"]).resolve())} for f in FX]
ref = run_cad_script(REF, Path("/tmp/encl_ref"), 1.27, fixtures=fxabs)
(LAB / "references" / "enclosure").mkdir(parents=True, exist_ok=True)
shutil.copy(ref.step_path, LAB / "references" / "enclosure" / "ref_enclosure.step")
(LAB / "references" / "enclosure" / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")
m = {x.metric: x.value for x in ref.measurements}
R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "exactly two solids: 'base' and 'lid'", "solid_count", "==", 2),
        R("R3", "no overlap between any parts, including the board", "asm_interference_mm3", "<=", 0.5),
        R("R4", "board rests on the base (contact, no gap)", "pair_gap_mm@base|board", "<=", 0.1),
        R("R5", "lid clears every component by at least 1 mm", "pair_gap_mm@lid|board", ">=", 1.0),
        R("R6", "lid is seated on the base (touching)", "pair_gap_mm@base|lid", "<=", 0.1),
        R("R7", "overall length <= 60 mm", "bbox_x_mm", "<=", 60.0), R("R8", "overall width <= 45 mm", "bbox_y_mm", "<=", 45.0),
        R("R9", "overall height <= 22 mm", "bbox_z_mm", "<=", 22.0),
        R("R10", "mass no more than 1.15x the reference enclosure", "mass_g", "<=", m["mass_g"] * 1.15)]
spec = {"objective": ("Design a two-part PETG enclosure (a base and a lid) for the circuit board supplied by the harness. The board is available in your script as "
                      "FIXTURES['board'] (a build123d Shape, already positioned; do not include it in your result). Return ONE build123d Compound of exactly two solids "
                      "labelled 'base' and 'lid' (set .label), with the lid seated on top of the base. The board must sit inside, supported by the base (e.g. standoffs "
                      "under the board corners), with every component clearing the lid by at least 1 mm and nothing overlapping. Printable in PETG without supports is preferred."),
        "material": "PETG", "frame_note": "Z up. The board is fixed in space (board bottom face at z=0); your enclosure is built around it.",
        "fixtures": FX, "requirements": reqs}
(LAB / "tasks" / TID).mkdir(parents=True, exist_ok=True)
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": "Reference is hand-authored by us around the same fixture; it shows feasibility, not professional quality.",
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in m.items() if "@" not in k}},
        "reference": {"id": "enclosure-ref", "name": "hand-authored two-part enclosure", "urls": [], "files": ["enclosure/ref_enclosure.step"]},
        "spec": spec}
(LAB / "tasks" / TID / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms = measure_all(LAB / "references" / "enclosure" / "ref_enclosure.step", t.spec, Path("/tmp/encl_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
print({k: round(v, 3) for k, v in {x.metric: x.value for x in ms}.items() if k.startswith(("pair_", "asm_", "mass", "bbox", "wall"))})
