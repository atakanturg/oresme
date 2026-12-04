"""Compare Oresme (spec + measure + revise loop) against a one-shot baseline on the same tasks.
Both are scored by the SAME independent hidden checks in cad_tasks.json (never shown to the model).

usage: python benchmarks/run.py --provider claude-code [--tasks plate_holes,washer]
"""
import argparse, json, re, tempfile
from pathlib import Path

from oresme.harness.cad_backend import SYSTEM, CadBackend
from oresme.harness.loop import run
from oresme.harness.requirements import Requirement
from oresme.agent.runner import run_agent
from oresme.harness.spec import specify_project
from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement
from oresme.tools.fea import FeaError, Load, Region, run_static_auto
from oresme.harness.validation import validate
from oresme.providers import Message, ProviderError, get_provider
from oresme.tools.cad import CadError, run_cad_script

TASKS = json.loads((Path(__file__).parent / "cad_tasks.json").read_text())


def score(script, task, workdir, params=None):
    """Independent hidden grading: geometry from the CAD kernel, FEA at a finer mesh than Oresme uses."""
    try:
        r = run_cad_script(script, workdir, task.get("density", 1.24), params=params)
        ms = list(r.measurements)
        if task.get("fea"):
            f = task["fea"]
            reg = lambda d: Region(d["axis"], d.get("side", "min"))
            res, _h = run_static_auto(r.step_path, task["E"], task["nu"], [reg(d) for d in f["fixed"]],
                             [Load(reg(d), tuple(d["force"])) for d in f["loads"]], f["h"])
            vm = {m.metric: m.value for m in res.measurements}
            ms += [Measurement("deflection_mm", vm["deflection_mm"], Evidence.SIMULATED, "hidden FEA"),
                   Measurement("safety_factor", task["yield"] / max(vm["max_von_mises_mpa"], 1e-9), Evidence.SIMULATED, "hidden FEA")]
    except (CadError, FeaError):
        return False
    reqs = [Requirement(f"C{i}", m, m, c, t, "", tol) for i, (m, c, t, tol) in enumerate(task["checks"])]
    return validate(reqs, ms).all_pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="claude-code")
    ap.add_argument("--tasks")
    ap.add_argument("--model")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--timeout", type=float)
    a = ap.parse_args()
    prov = get_provider(a.provider, **({"model": a.model} if a.model else {}), **({"timeout": a.timeout} if a.timeout else {}))
    sel = a.tasks.split(",") if a.tasks else None
    rows = []
    for t, _run in [(t, r) for t in TASKS for r in range(a.runs)]:
        if sel and t["id"] not in sel:
            continue
        tmp = Path(tempfile.mkdtemp())
        try:
            text = prov.complete([Message("system", SYSTEM), Message("user", t["objective"])]).text
            m = re.search(r"```(?:python)?\n(.*?)```", text, re.S)
            base = score((m.group(1) if m else text), t, tmp / "base")
        except ProviderError as e:
            base = False
            print(f"  baseline provider error: {e}", flush=True)
        print(f"{t['id']:12} baseline={'PASS' if base else 'FAIL'}", flush=True)
        iters = 0
        try:
            res = run_agent(specify_project(t["objective"], prov), prov, tmp / "oresme", max_steps=25)
            iters = res.steps
            ores = res.delivered and score(res.state.script, t, tmp / "final", res.state.params)
        except ProviderError as e:
            ores = False
            print(f"  oresme provider error: {e}", flush=True)
        rows.append((t["id"], base, ores, iters))
        print(f"{t['id']:12} oresme={'PASS' if ores else 'FAIL'} iters={iters}", flush=True)
    print(f"\nbaseline {sum(r[1] for r in rows)}/{len(rows)}  oresme {sum(r[2] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    main()
