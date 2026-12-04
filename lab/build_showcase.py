"""Curated gallery: the strongest harness-built deliverables (lab f-runs + vague-prompt children), exported fresh into a new dir."""
import json, sys, traceback
from pathlib import Path
from oresme.app import gallery as G

R = Path("lab/runs")
picks = {}
for pat in ("arm2dof-v1-f1-*", "pantilt-v1-f1-*", "pantilt-v1-f2-*", "led-lamp-v1-f1-*"):
    for d in sorted(R.glob(pat)):
        if (d / "deliverable" / "design.py").exists():
            picks[d.name.rsplit("-", 1)[0] + "__lab"] = (d / "deliverable", "Lab task, harness arm (passed the task's gated spec)")
for p in sorted(R.glob("vague5/*/harness/*-[2-9]")):
    if (p / "design.py").exists() or list(p.glob("*.kicad_sch")):
        picks[f"{p.parent.parent.name}__{p.name[-1]}"] = (p, "Vague-prompt child project (harness decomposition)")
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
cards = []
for name, (d, label) in picks.items():
    rep = (d / "REPORT.md").read_text() if (d / "REPORT.md").exists() else ""
    ok = True if "VERIFIED" in rep and "NOT VERIFIED" not in rep else (False if "NOT VERIFIED" in rep else None)
    try:
        dd = out / "_src" / name
        if not dd.exists():
            import shutil; shutil.copytree(d, dd)
        tid = name.split("__")[0].rsplit("-", 1)[0]
        tj = Path("lab/tasks") / tid / "task.json"
        if name.endswith("__lab") and tj.exists() and not (dd / ".oresme").exists():     # lab deliverables: fixtures come from the task spec
            fx = json.loads(tj.read_text())["spec"].get("fixtures") or []
            (dd / ".oresme").mkdir(); (dd / ".oresme" / "state.json").write_text(json.dumps(
                {"discipline": "mechanical", "fixtures": [{**f, "step": str((tj.parent / f["step"]).resolve())} for f in fx]}))
        cards.append(G._card(dd, {"delivered": ok, "request": f"{label}: {name}"}, out))
        print("ok", name)
    except Exception:
        print("FAIL", name); traceback.print_exc(limit=2)
page = ("<!doctype html><meta charset=utf-8><title>Oresme showcase</title>"
        f'<script type="module">{(Path(G.__file__).parent / "static" / "model-viewer.min.js").read_text()}</script>'
        f"<style>{G.CSS}</style><header><h1>Oresme showcase</h1><p>Harness-built models and circuits. Badges reflect each REPORT.md; "
        "passing checks is not a safety or certification claim.</p></header><div class=grid>" + "".join(cards) + "</div>")
(out / "index.html").write_text(page)
print(out / "index.html")
