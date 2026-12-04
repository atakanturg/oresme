"""Vague-prompt evaluation: 12 general prompts with deterministic rubrics, and a raw-vs-harness comparison runner.

  python lab/author_vague_prompts.py --provider codex --out lab/runs/vague   # REAL runs (Codex only; never from unit tests)

Rubric checks (score_brief) need no model: they judge the compiled Brief. The runner additionally scores the final project."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from oresme.harness.intent import Brief, default_keys, matched_objects

# id, prompt, subsystem keyword groups (each group needs >=1 hit in subsystem name/role), expected disciplines (any), expected default objects
PROMPTS = [
    ("robot-arm", "make me a robot arm", [["arm", "link", "structure"], ["motor", "actuator", "servo", "joint"], ["control", "driver", "electronics"]], ["mechatronic", "mechanical"], ["robot_arm"]),
    ("desk-lamp", "a desk lamp", [["base", "stand", "arm", "body"], ["led", "light", "driver", "electronics"]], ["mechatronic", "mechanical", "electronics"], ["desk_lamp"]),
    ("weather-station", "a weather station", [["sensor", "board", "electronics"], ["enclosure", "housing", "case"]], ["mechatronic", "electronics"], ["weather_station"]),
    ("phone-stand", "phone stand for my desk", [["stand", "body", "base", "holder"]], ["mechanical", "print"], ["phone_stand"]),
    ("sensor-box", "a box for my sensor board", [["enclosure", "housing", "box", "case"]], ["mechanical", "mechatronic", "print"], ["enclosure"]),
    ("motor-mount", "a bracket to hold a stepper motor", [["bracket", "mount"]], ["mechanical", "print"], ["bracket"]),
    ("plant-monitor", "something to tell me when my plant needs water", [["sensor", "electronics", "board"], ["enclosure", "housing", "probe", "case"]], ["mechatronic", "electronics"], []),
    ("cable-organizer", "cable organizer for my desk", [["organizer", "clip", "body", "holder"]], ["mechanical", "print"], []),
    ("pan-tilt", "a pan tilt camera mount", [["mount", "bracket", "frame", "structure"], ["motor", "servo", "actuator"]], ["mechatronic", "mechanical"], ["bracket"]),
    ("led-driver", "a circuit to drive some LEDs from a battery", [["driver", "circuit", "led", "electronics"]], ["electronics"], []),
    ("gear-box", "small gearbox for a hobby motor", [["gear", "housing", "case"]], ["mechanical", "mechatronic"], []),
    ("rpi-case", "a case for a raspberry pi with a fan", [["case", "enclosure", "housing"], ["fan", "cooling"]], ["mechanical", "mechatronic"], ["enclosure"]),
]


def score_brief(brief: Brief, rubric: dict) -> dict[str, bool]:
    keys = default_keys()
    text = [(s["name"] + " " + s["role"]).lower() for s in brief.subsystems]
    checks = {
        "subsystems_surfaced": all(any(k in t for t in text for k in grp) for grp in rubric["subsystems"]),
        "discipline_ok": any(d in brief.disciplines for d in rubric["disciplines"]),
        "questions_le_3": len(brief.open_questions) + len(brief.answers) <= 3 or len(brief.open_questions) <= 3,
        "questions_have_defaults": all(q.get("default") for q in brief.open_questions),
        "every_number_tagged": all(r.get("provenance") in ("user_stated", "inferred", "domain_default") for r in brief.requirements if "target" in r or "metric" in r),
        "defaults_in_bounds": all(
            lo <= r["target"] <= hi
            for r in brief.requirements if r["provenance"] == "domain_default" and "target" in r
            for k in [r["source"].split(":", 1)[1].split(" ")[0]] if k in keys
            for lo, hi in [(keys[k]["min"], keys[k]["max"])]),
        "no_invented_numbers": all("target" not in r for r in brief.requirements if r["provenance"] == "inferred"),
        "defaults_injected": (not rubric["objects"]) or any(r["provenance"] == "domain_default" for r in brief.requirements)
        or not any(v.get("metric") for o in rubric["objects"] for v in __import__("oresme.harness.intent", fromlist=["load_defaults"]).load_defaults()["objects"][o]["params"].values()),
    }
    return checks


def rubrics() -> dict[str, dict]:
    return {i: {"prompt": p, "subsystems": s, "disciplines": d, "objects": o} for i, p, s, d, o in PROMPTS}


def discipline_hint(rubric: dict) -> str:
    """The SAME classification for both arms (the raw arm used to fail with 'could not tell whether mechanical or electronics')."""
    dis = rubric["disciplines"]
    return "electronics" if dis == ["electronics"] else "mechanical"


_TRIVIAL = ("is_valid", "solid_count")


def score_outcome(brief: Brief | None = None, report: str = "", subsystems_built: int = 1) -> dict:
    """Deterministic outcome score (no model). Counts:
    gated        - requirements the harness will actually gate (metric-bearing, excluding the two trivial is_valid/solid_count), from the brief,
                   else from the REPORT ledger for the raw arm
    cases        - harness-owned cases synthesized by code
    subsystems   - subsystem projects built
    manual_ratio - manual checks / (manual + gated); LOWER is better (0 = everything stated is measured)
    assumptions  - items reported under 'Assumptions made on your behalf'"""
    import re
    if brief is not None:
        gated = [r for r in brief.requirements if r.get("metric") and r["metric"].partition("@")[0] not in _TRIVIAL]
        manual = len(brief.manual_checks)
        cases = len([c for c in brief.cases if c.get("kind") != "spec_fields"])
        assumptions = len(brief.assumptions) + len([r for r in brief.requirements if r["provenance"] == "domain_default"])
        n_gated = len(gated)
    else:
        rows = [l for l in re.findall(r"^(?:PASS|FAIL|UNMEASURED|ASSUMED|UNTESTED)\s+(\S+)", report, re.M)]
        n_gated = len([r for r in rows if r.rstrip(":") not in ("R1", "R2")])   # R1/R2 are the generic valid/single-solid pair
        m = re.search(r"## Manual checks[^\n]*\n(.*?)(?=\n## |\Z)", report, re.S)
        manual = len([l for l in (m.group(1).splitlines() if m else []) if l.startswith("- ")])
        cases = 0
        assumptions = 0
    sec = re.search(r"## Assumptions made on your behalf[^\n]*\n(.*?)(?=\n## |\Z)", report, re.S)
    if sec:
        assumptions = max(assumptions, len([l for l in sec.group(1).splitlines() if l.startswith("- ")]))
    tot = n_gated + manual
    return {"gated": n_gated, "cases": cases, "subsystems": subsystems_built, "manual": manual,
            "manual_ratio": round(manual / tot, 3) if tot else 0.0, "assumptions": assumptions}


def score_project(path: Path) -> dict:
    """score_outcome for a project folder or a decomposed group folder (SYSTEM.md present)."""
    group = (path / "SYSTEM.md").exists()
    bj = path / ("brief.json" if group else ".oresme/brief.json")
    brief = Brief.from_dict(json.loads(bj.read_text())) if bj.exists() else None
    reps = [p / "REPORT.md" for p in (sorted(x for x in path.parent.iterdir() if x.is_dir() and (x / "REPORT.md").exists()) if group else [path])]
    text = "\n".join(r.read_text() for r in reps if r.exists())
    return score_outcome(brief, text, max(1, len(reps)) if group else 1)


def run_arm(arm: str, prompt: str, provider, parent: Path, max_steps: int, discipline: str | None = None) -> dict:
    from oresme.app import project
    t0 = time.time()
    try:
        if arm == "harness":   # the same path as `oresme new`: one brief, then auto-decompose when it has several subsystems
            from oresme.app import plan as planner
            brief = planner.plan(prompt, provider, "auto", None, lambda m: None)
            if planner.should_decompose(brief):
                made = planner.decompose(brief, provider, parent, lambda m: None, max_steps=max_steps, no_open=True)
                group = made[0].parent / next(d.name for d in made[0].parent.iterdir() if (d / "SYSTEM.md").exists())
                status = [planner.measured(m)["status"] for m in made]
                return {"arm": arm, "project": str(group), "delivered": all(x.startswith("VERIFIED") for x in status), "steps": None, "secs": round(time.time() - t0),
                        "subsystems": len(made), "status": status, "outcome": score_project(group)}
            o = project.create(prompt, provider, parent, discipline, max_steps=max_steps, no_open=True, plan="auto", brief=brief)
        else:
            o = project.create(prompt, provider, parent, discipline, max_steps=max_steps, no_open=True, plan="off")
        rep = (o.project / "REPORT.md").read_text()
        bj = o.project / ".oresme" / "brief.json"
        return {"arm": arm, "project": str(o.project), "delivered": o.result.delivered, "steps": o.result.steps, "secs": round(time.time() - t0),
                "assumptions_reported": "Assumptions made on your behalf" in rep, "manual_checks": "Manual checks" in rep,
                "outcome": score_outcome(Brief.from_dict(json.loads(bj.read_text())) if bj.exists() else None, rep)}
    except Exception as e:  # noqa: BLE001
        return {"arm": arm, "error": str(e), "secs": round(time.time() - t0)}


def merge_results(out: Path) -> list[dict]:
    """Per-id files results/<id>.json (written by whichever process ran that id) -> one results.json, in PROMPTS order."""
    order = [p[0] for p in PROMPTS]
    rows = []
    for f in sorted((out / "results").glob("*.json"), key=lambda f: order.index(f.stem) if f.stem in order else 99):
        try:
            rows.append(json.loads(f.read_text()))
        except json.JSONDecodeError:
            continue
    (out / "results.json").write_text(json.dumps(rows, indent=2))
    return rows


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="codex"); ap.add_argument("--model")
    ap.add_argument("--out", default="lab/runs/vague"); ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--only"); ap.add_argument("--arms", default="raw,harness")
    ap.add_argument("--merge-only", action="store_true", help="just merge results/<id>.json into results.json")
    a = ap.parse_args(argv)
    out = Path(a.out); (out / "results").mkdir(parents=True, exist_ok=True)
    if a.merge_only:
        print(len(merge_results(out)), "rows merged")
        return 0
    from oresme.providers import get_provider
    prov = get_provider(a.provider, **({"model": a.model} if a.model else {}))
    for rid, r in rubrics().items():
        if a.only and rid != a.only:
            continue
        row = {"id": rid, "prompt": r["prompt"]}
        dis = discipline_hint(r)
        for arm in a.arms.split(","):
            row[arm] = run_arm(arm, r["prompt"], prov, out / rid / arm, a.max_steps, dis)
        if "harness" in row and "project" in row["harness"]:
            bj = Path(row["harness"]["project"]) / ".oresme" / "brief.json"
            if bj.exists():
                row["harness"]["rubric"] = score_brief(Brief.from_dict(json.loads(bj.read_text())), r)
        (out / "results" / f"{rid}.json").write_text(json.dumps(row, indent=2))   # per-id file: parallel processes never overwrite each other
        merge_results(out)
        print(rid, {k: v.get("delivered", v.get("error")) for k, v in row.items() if isinstance(v, dict)}, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
