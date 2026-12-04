"""Run the deterministic calibration suites and save qualified evidence (JSON + markdown).

See docs/CALIBRATION.md for interpretation. Rows marked UNVERIFIED are never passes.
"""
from __future__ import annotations

import importlib
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "lab" / "projects" / "calibration"
sys.path.insert(0, str(HERE))
import _common  # noqa: F401,E402  (adds src/ to sys.path)


def _safe(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


def run(out: Path = OUT) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    suites = {}
    for name in ("cal_formulas", "cal_fea", "cal_materials", "cal_actuators", "cal_spice", "cal_thermal"):
        started = time.monotonic()
        try:
            rows = importlib.import_module(name).rows()
            suites[name] = {"status": "completed", "seconds": time.monotonic() - started, "rows": rows}
        except Exception as exc:
            suites[name] = {"status": "error", "seconds": time.monotonic() - started,
                            "error": f"{type(exc).__name__}: {str(exc)[:500]}", "rows": []}
    payload = {"title": "Deterministic formula and FEA calibration", "n": 1,
               "reference_quality": "mixed: hand-derived closed forms (cal_formulas, cal_fea, cal_thermal) and published datasheet/paper numbers with URLs (cal_materials, cal_actuators, cal_spice, cal_thermal); URLs came from web search snippets, full PDFs were not all opened",
               "published_data_verified": "partial",
               "suites": _safe(suites)}
    (out / "calibration.json").write_text(json.dumps(payload, indent=2, allow_nan=False))
    lines = ["# Deterministic calibration results", "",
             "Single-run checks against hand-derived closed forms and published datasheet/paper numbers (URLs per row). "
             "Agreement shows the library reproduces its references; it does not establish that a built part or circuit will work.", "",
             "The deliberately out-of-domain thin-wall pressure case (D/t = 3) is a domain-limit control, not an expected pass. "
             "The clamped-edge FEA peak stress is marked mesh-sensitive and is not a stable acceptance target.", "",
             "| Suite | Status | Rows | OK | Optimistic | Conservative | Unverified |", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, suite in suites.items():
        rows = suite["rows"]
        counts = {v: sum(1 for row in rows if row.get("verdict") == v) for v in ("OK", "OPTIMISTIC", "CONSERVATIVE", "UNVERIFIED")}
        lines.append(f"| {name} | {suite['status']} | {len(rows)} | {counts['OK']} | {counts['OPTIMISTIC']} | {counts['CONSERVATIVE']} | {counts['UNVERIFIED']} |")
    for name, suite in suites.items():
        lines += ["", f"## {name}", ""]
        if suite.get("error"):
            lines.append(f"Suite error: `{suite['error']}`")
            continue
        lines += ["| Verdict | Check | Tool | Reference | Error | Source / note |", "|---|---|---:|---:|---:|---|"]
        for row in suite["rows"]:
            note = (row.get("source", "") + ("; " + row["note"] if row.get("note") else "")).replace("|", "\\|")
            lines.append(f"| {row.get('verdict')} | {row.get('item')} | {row.get('tool')} | {row.get('ref')} {row.get('unit','')} | {row.get('err_pct')}% | {note} |")
    (out / "CALIBRATION.md").write_text("\n".join(lines) + "\n")
    return payload


if __name__ == "__main__":
    result = run(Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else OUT)
    print(json.dumps({"out": str(Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else OUT),
                      "suites": {k: {"status": v["status"], "rows": len(v["rows"]), "error": v.get("error")}
                                 for k, v in result["suites"].items()}}, indent=2))
