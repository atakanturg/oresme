"""led-lamp-v1: desk-lamp head = vented two-part PETG enclosure (base+lid) housing a harness-owned PCB (STEP fixture) with a 2 W LED heat load.
FIT (fixture) + THERMAL (natural convection, PETG service gate) + VENTS + PRINTABILITY. Reference is hand-authored by us (NOT a professional design).
Run from the repo root: python lab/author_led_lamp.py"""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from oresme.harness.rules import gate_requirements
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all
from oresme.tools.cad import run_cad_script
from _tighten import tighten

LAB = Path("lab"); TID = "led-lamp-v1"; TD = LAB / "tasks" / TID
TD.mkdir(parents=True, exist_ok=True); (LAB / "references" / "led_lamp").mkdir(parents=True, exist_ok=True)
shutil.copy(LAB / "tasks" / "enclosure-fit-v1" / "board.step", TD / "board.step")     # routed two-stage-amplifier board exported by our own pcb tools
FX = [{"name": "board", "step": "board.step", "pos": [0, 0, 0]}]
fxabs = [{**f, "step": str((TD / f["step"]).resolve())} for f in FX]
REF = """from build123d import *
x0, x1, y0, y1 = 25.0, 66.5, -54.75, -25.0
c = 1.0; w = 2.0; fl = 3.0
ix0, ix1, iy0, iy1 = x0 - c, x1 + c, y0 - c, y1 + c
cx, cy = (ix0 + ix1) / 2, (iy0 + iy1) / 2
IW, IL = ix1 - ix0, iy1 - iy0
zf = -fl
fw, fth = 8.0, 3.0                                   # heat-spreading flange around the foot
foot = Pos(cx, cy, zf - w - fth / 2 + fth) * Box(IW + 2 * w + 2 * fw, IL + 2 * w + 2 * fw, fth)
outer = Pos(cx, cy, (zf - w + 5) / 2) * Box(IW + 2 * w, IL + 2 * w, 5 - (zf - w))
cav = Pos(cx, cy, (zf + 5) / 2 + 0.5) * Box(IW, IL, 5 - zf + 1)
base = (outer + Pos(cx, cy, zf - w + fth / 2) * Box(IW + 2 * w + 2 * fw, IL + 2 * w + 2 * fw, fth)) - cav
for sx in (x0 + 2, x1 - 2):
    for sy in (y0 + 2, y1 - 2):
        base += Pos(sx, sy, (zf + 0) / 2) * Box(4, 4, 0 - zf)
for i in range(5):
    for j in (-1, 1):
        base -= Pos(cx - 10 + 5 * i, cy + 8 * j * 0.9 + 0, zf - w + fth / 2) * Cylinder(1.5, fth + 1)
base.label = "base"
top_z = 12.0
lid_plate = Pos(cx, cy, top_z + w / 2) * Box(IW + 2 * w, IL + 2 * w, w)
skirt = Pos(cx, cy, (5.05 + top_z) / 2) * (Box(IW + 2 * w, IL + 2 * w, top_z - 5.05) - Box(IW, IL, top_z - 5.05 + 1))
lid = lid_plate + skirt
for i in range(7):
    for j in (-1, 0, 1):
        lid -= Pos(cx - 15 + 5 * i, cy + 7 * j, top_z + w / 2) * Cylinder(1.5, w + 1)
lid.label = "lid"
result = Compound(children=[base, lid])
"""
ref = run_cad_script(REF, Path("/tmp/lamp_ref"), 1.27, fixtures=fxabs)
REFSTEP = LAB / "references" / "led_lamp" / "ref_led_lamp.step"
shutil.copy(ref.step_path, REFSTEP)
(LAB / "references" / "led_lamp" / "SOURCE.txt").write_text("Hand-authored by the Oresme authors (build123d). Not a professional design.\n")

TC = {"id": "T1", "ambient_c": 25, "description": "LED module dissipates 2 W into the lamp base: 2 W uniform over the base's lowest (mounting) face; natural convection h=10 W/m2K on all surfaces, 25 C ambient",
      "heat": [{"axis": "z", "side": "min", "tol": 0.3, "power_w": 2.0}], "convection": [{"all": True, "h": 10.0, "ambient_c": 25.0}], "fixed_temp": []}
probe = {"objective": "x", "material": "PETG", "fixtures": FX, "thermal_cases": [TC], "supports_allowed": True,
         "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}]}
from oresme.harness.spec import spec_from_dict
def load_task_dict(spec):
    s = json.loads(json.dumps(spec)); [f.__setitem__("step", str((TD / f["step"]).resolve())) for f in s["fixtures"]]
    return spec_from_dict(s)
ms = {m.metric: m.value for m in measure_all(REFSTEP, load_task_dict(probe), Path("/tmp/lamp_probe"))}
keys = ["is_valid", "solid_count", "mass_g", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "asm_interference_mm3", "pair_gap_mm@base|board", "pair_gap_mm@lid|board", "pair_gap_mm@base|lid",
        "hole_count", "min_hole_diameter_mm", "min_feature_mm", "max_temp_c@T1", "max_temp_margin_c@T1", "thermal_change_pct@T1", "support_fraction", "printable_orientation_ok", "mesh_watertight", "longest_bridge_mm"]
print({k: ms.get(k) for k in keys})

R = lambda i, t, k, c, v, tol=0: {"id": i, "text": t, "metric": k, "comparator": c, "target": float(f"{v:.6g}"), "tolerance": tol}
reqs = [R("R1", "valid solids", "is_valid", "==", 1),
        R("R2", "exactly two solids: 'base' and 'lid'", "solid_count", "==", 2),
        R("R3", "no overlap between any parts, including the board", "asm_interference_mm3", "<=", 0.5),
        R("R4", "board rests on the base (contact, no gap)", "pair_gap_mm@base|board", "<=", 0.1),
        R("R5", "lid clears every component by at least 1 mm", "pair_gap_mm@lid|board", ">=", 1.0),
        R("R6", "lid seated on the base with a small print clearance: gap <= 0.2 mm", "pair_gap_mm@base|lid", "<=", 0.2),
        R("R6b", "lid not fused to the base: gap >= 0.02 mm (touching solids make the print mesh non-manifold)", "pair_gap_mm@base|lid", ">=", 0.02),
        R("R7", "ventilation: at least 12 round vent holes (counted by hole_count)", "hole_count", ">=", 12),
        R("R7b", "every vent hole >= 2.5 mm so it prints open", "min_hole_diameter_mm", ">=", 2.5),
        R("R8", "peak temperature of the lamp head under the 2 W case at most (C)", "max_temp_c@T1", "<=", ms["max_temp_c@T1"] + 6.0),
        R("R9", "thermal solution converged between meshes: change <= 5 %", "thermal_change_pct@T1", "<=", 5.0),
        R("R10", "watertight printable mesh", "mesh_watertight", "==", 1),
        R("R11", "overall length <= 75 mm", "bbox_x_mm", "<=", 75.0), R("R12", "overall width <= 62 mm", "bbox_y_mm", "<=", 62.0),
        R("R13", "overall height <= 26 mm", "bbox_z_mm", "<=", 26.0),
        R("R14", "mass no more than 1.2x the reference head", "mass_g", "<=", ms["mass_g"] * 1.2)]
spec = {"objective": ("Design the head of a desk lamp: a two-part PETG enclosure (a base and a lid) around the LED/driver circuit board supplied by the harness. The board is available in your script as "
        "FIXTURES['board'] (a build123d Shape, already positioned; do not include it in your result). Return ONE build123d Compound of exactly two solids labelled 'base' and 'lid' (set .label), "
        "the lid seated on the base with a small print clearance (0.02-0.2 mm gap; truly touching solids make the print mesh non-manifold). The board must sit inside, supported by the base (e.g. standoffs under the board corners), with every component clearing the lid by at least 1 mm and nothing overlapping. "
        "Heat: the LED module dissipates 2 W into the lamp base; the harness models this as 2 W spread uniformly over the base's lowest (mounting) face, with natural convection (h = 10 W/m2K) on every surface "
        "and 25 C ambient (thermal case T1), and simulates the steady-state peak temperature. The head must be vented so air can flow through it (round holes through the lid and/or base), keep the peak "
        "temperature under the stated limit and below PETG's maximum service temperature, and be a watertight printable PETG mesh. Overall size at most 75 x 62 x 26 mm (X x Y x Z). Vents are round holes (at least 12, each at least 2.5 mm)."),
        "material": "PETG", "supports_allowed": True,
        "frame_note": "Z up. The board is fixed in space (board bottom face at z=0); your enclosure is built around it. The base's lowest face is the heat-input face of thermal case T1.",
        "fixtures": FX, "thermal_cases": [TC], "requirements": reqs}
task = {"id": TID, "discipline": "mechanical", "version": 1, "contamination_risk": "low",
        "fairness_note": ("Reference hand-authored by us around the same fixture (feasibility only). THERMAL CAVEAT: the harness thermal model sees only the enclosure solids (not the board), the heat is applied to the "
                          "base's lowest face, convection is a constant h on ALL surfaces incl. vent walls and no radiation: the peak temperature is therefore only weakly sensitive to vents "
                          "(they add wetted area / remove material) and is NOT the board-face temperature. Printability: the harness prints the ASSEMBLED compound as one mesh, where a closed lid over a cavity always needs supports, so a support-free gate is unsatisfiable and only watertightness/min-feature are gated (the two parts would print separately). "
                          "Peak temperature limit = reference + 6 C; the PETG service gate (65 C, assumed handbook) binds automatically."),
        "derivation": {"reference_metrics": {k: round(v, 4) for k, v in ms.items() if "@" not in k or k.endswith(("T1", "base|board", "lid|board", "base|lid"))}, "slack": "peak T +6 C, mass x1.2, vents >=12"},
        "reference": {"id": "led-lamp-ref", "name": "hand-authored vented lamp head", "urls": [], "files": ["led_lamp/ref_led_lamp.step"]}, "spec": spec}
(TD / "task.json").write_text(json.dumps(task, indent=1))
t = load_task(TID)
ms2 = measure_all(REFSTEP, t.spec, Path("/tmp/lamp_score"))
rep = validate(t.spec.requirements + gate_requirements(t.spec), ms2)
print("reference passes:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
print("slack: peak %.2f vs limit %.2f; margin to PETG gate %.2f C; vents %s; mass %.2f" % (ms["max_temp_c@T1"], ms["max_temp_c@T1"] + 6, ms["max_temp_margin_c@T1"], ms["hole_count"], ms["mass_g"]))
if rep.all_pass:
    tighten(LAB, TID, REFSTEP, {"R8": float(f"{ms['max_temp_c@T1'] + 1.5:.6g}"), "R13": 22.0, "R11": 66.0, "R12": 55.0, "R14": float(f"{ms['mass_g'] * 1.05:.6g}")}, Path("/tmp/lamp_t"))
