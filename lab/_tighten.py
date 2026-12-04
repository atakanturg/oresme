"""Shared helper for lab authoring scripts: write <tid>-t1 (tightened targets) ONLY if the reference still passes it."""
import json, shutil, hashlib
from pathlib import Path
from oresme.harness.rules import gate_requirements
from oresme.harness.validation import validate
from oresme.lab.pipeline import load_task, measure_all

def tighten(lab: Path, tid: str, ref_step: Path, targets: dict, workdir: Path, suffix: str = "t1", ms=None):
    src = lab / "tasks" / tid / "task.json"
    t = json.loads(src.read_text())
    t2 = json.loads(json.dumps(t))
    for r in t2["spec"]["requirements"]:
        if r["id"] in targets:
            r["target"] = targets[r["id"]]
    nid = f"{tid}-{suffix}"
    t2["id"] = nid
    t2["transform"] = {"kind": "tighten", "targets": targets}
    t2["derived_from"] = {"task": tid, "sha256": hashlib.sha256(src.read_bytes()).hexdigest()}
    d = lab / "tasks" / nid
    d.mkdir(parents=True, exist_ok=True)
    for f in (lab / "tasks" / tid).iterdir():
        if f.name != "task.json" and f.is_file():
            shutil.copy(f, d / f.name)
    (d / "task.json").write_text(json.dumps(t2, indent=1))
    tt = load_task(nid)
    ms = measure_all(ref_step, tt.spec, workdir / nid)
    rep = validate(tt.spec.requirements + gate_requirements(tt.spec), ms)
    print(f"{nid}: reference passes: {rep.all_pass}", [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()])
    if not rep.all_pass:
        shutil.rmtree(d)
        print(f"{nid}: REMOVED (reference fails the tightened variant)")
    return rep.all_pass
