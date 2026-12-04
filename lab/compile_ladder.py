"""Compile all 24 ladder prompts through the deterministic (no model) intent path and report coverage.

    PYTHONPATH=src .venv/bin/python lab/compile_ladder.py [--json] [--brief ID]

Per prompt: matched object classes vs the expected ones, #harness cases, #subsystems, #questions, #manual checks. No LLM calls."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from oresme.harness.intent import compile_intent, matched_objects, render_brief

LADDER = Path(__file__).with_name("prompts") / "ladder.json"


def run() -> list[dict]:
    rows = []
    for p in json.loads(LADDER.read_text())["prompts"]:
        exp = [e.replace("NEW:", "") for e in p["expected_object_classes"]]
        b = compile_intent(p["prompt"], None)   # provider=None -> deterministic path
        got = matched_objects(p["prompt"])
        rows.append({"id": p["id"], "matched": got, "missing": [e for e in exp if e not in got], "extra": [g for g in got if g not in exp],
                     "cases": len(b.cases), "case_ids": [c["id"] for c in b.cases], "subsystems": len(b.subsystems), "questions": len(b.open_questions),
                     "requirements": len(b.requirements), "manual_checks": len(b.manual_checks), "detail_gate": b.spec_fields.get("detail_min"),
                     "process": b.spec_fields.get("process", ""), "brief": b})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", help="print the rendered brief of one prompt id")
    a = ap.parse_args()
    rows = run()
    if a.brief:
        print(render_brief(next(r for r in rows if r["id"] == a.brief)["brief"]))
        return 0
    for r in rows:
        r.pop("brief")
    if a.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{'id':9} {'cases':>5} {'subs':>4} {'qs':>3} {'reqs':>4} {'man':>3}  matched (missing expected in [..])")
    for r in rows:
        print(f"{r['id']:9} {r['cases']:5d} {r['subsystems']:4d} {r['questions']:3d} {r['requirements']:4d} {r['manual_checks']:3d}  {','.join(r['matched']) or '-'}" + (f"  [{','.join(r['missing'])}]" if r["missing"] else ""))
    miss = sum(len(r["missing"]) for r in rows)
    print(f"\n{len(rows)} prompts, {sum(1 for r in rows if not r['missing'])} fully matched, {miss} expected classes unmatched, {sum(1 for r in rows if r['cases'] == 0)} with no harness case")
    return 0


if __name__ == "__main__":
    sys.exit(main())
