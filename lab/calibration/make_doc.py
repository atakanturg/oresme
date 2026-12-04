"""Build docs/CALIBRATION.md from lab/projects/calibration/calibration.json (run run.py first). Deterministic."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
data = json.loads((ROOT / "lab" / "projects" / "calibration" / "calibration.json").read_text())
TITLES = {"cal_materials": "1. FDM material database vs published printed-part data", "cal_formulas": "2a. Classical formulas vs closed-form / textbook values",
          "cal_fea": "2b. FEA vs closed form", "cal_actuators": "3. Motor / servo database vs datasheets", "cal_spice": "4. SPICE application circuits vs datasheet formulas",
          "cal_thermal": "5. Thermal"}
ORDER = ["cal_materials", "cal_formulas", "cal_fea", "cal_actuators", "cal_spice", "cal_thermal"]


def fmt(x):
    if isinstance(x, str):
        return x
    return f"{x:.4g}"


head = (ROOT / "lab" / "calibration" / "doc_head.md").read_text()
tail = (ROOT / "lab" / "calibration" / "doc_tail.md").read_text()
tot = {"OK": 0, "OPTIMISTIC": 0, "CONSERVATIVE": 0, "UNVERIFIED": 0}
body = []
for name in ORDER:
    s = data["suites"][name]
    body += ["", f"### {TITLES[name]}", ""]
    if s["status"] != "completed":
        body.append(f"Suite error: `{s.get('error')}`")
        continue
    body += ["| Verdict | Check | Tool | Reference | Err % | Source / note |", "|---|---|---:|---:|---:|---|"]
    for r in s["rows"]:
        tot[r["verdict"]] = tot.get(r["verdict"], 0) + 1
        e = r["err_pct"]
        e = e if isinstance(e, str) else f"{e:+.1f}"
        note = (r.get("source", "") + ("; " + r["note"] if r.get("note") else "")).replace("|", "\\|")
        body.append(f"| {r['verdict']} | {r['item']} | {fmt(r['tool'])} | {fmt(r['ref'])} {r.get('unit', '')} | {e} | {note} |")
summary = f"**Totals: {tot['OK']} OK, {tot['OPTIMISTIC']} OPTIMISTIC, {tot['CONSERVATIVE']} CONSERVATIVE, {tot['UNVERIFIED']} UNVERIFIED** ({sum(tot.values())} rows). Re-generate: `lab/calibration/run.py` then `lab/calibration/make_doc.py`."
(ROOT / "docs" / "CALIBRATION.md").write_text(head + "\n" + summary + "\n" + "\n".join(body) + "\n\n" + tail)
print(summary)
