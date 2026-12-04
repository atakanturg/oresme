"""Build and score the hand-authored finger reference against frozen task cases."""
import json
import shutil
from pathlib import Path

from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import measure_all
from oresme.tools.cad import run_cad_script

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
TASK = json.loads((HERE / "finger_gripper_task.json").read_text())
OUT = HERE / "reference"
OUT.mkdir(exist_ok=True)
source = (HERE / "finger_gripper_reference.py").read_text()
run = run_cad_script(source, OUT / "build", 1.27, part_density={"palm": 1.27, "finger": 1.27})
shutil.copy2(run.step_path, OUT / "ref_finger_gripper.step")
shutil.copy2(run.step_path.with_name("mech.json"), OUT / "mech.json")
shutil.copy2(run.step_path.with_name("parts.json"), OUT / "parts.json")
(OUT / "SOURCE.txt").write_text("Hand-authored Oresme feasibility fixture. Not a professional or physically validated design.\n")
spec = spec_from_dict(TASK["spec"])
measurements = measure_all(OUT / "ref_finger_gripper.step", spec, OUT / "score")
report = validate(spec.requirements + gate_requirements(spec), measurements)
metrics = {m.metric: m.value for m in measurements}
from sys import path
path.insert(0, str(ROOT / "lab"))
from functional_print import analytic_load, evaluate

print("harness pass:", report.all_pass)
print("failures:", [(f.requirement.id, f.status, None if f.measurement is None else f.measurement.value) for f in report.failures()])
print("functional ledger:", evaluate(metrics))
print("independent load screen:", analytic_load())
