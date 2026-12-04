"""Summarize the current v3 geometry and support evidence for the gallery."""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def evaluate() -> dict:
    sources = {name: HERE / name for name in ("checks.json", "sim_results.json", "review/visual_review.json", "connectivity.json")}
    missing = [name for name, path in sources.items() if not path.is_file()]
    if missing:
        return {"status": "incomplete", "missing": missing, "reasons": ["Required review evidence is missing"]}
    checks = json.loads(sources["checks.json"].read_text())
    sim = json.loads(sources["sim_results.json"].read_text())
    visual = json.loads(sources["review/visual_review.json"].read_text())
    conn = json.loads(sources["connectivity.json"].read_text())
    neutral = len(checks.get("neutral", []))
    sweeps = checks.get("sweeps", [])
    sweep_hits = sum(bool(case.get("new_hits")) for case in sweeps)
    verdict = sim.get("verdict", {})
    reasons = []
    if not conn.get("pass"):
        reasons.append("connectivity gate failed: " + str([j["joint"] for j in conn.get("joints", []) if not j["ok"]] + conn.get("components_unreached", []) + [f["part"] for f in conn.get("floating", [])])[:200])
    if visual.get("gate") != "pass":
        reasons.append("visual gate is %s, not pass" % visual.get("gate"))
    if neutral:
        reasons.append(f"{neutral} neutral-pose solid interferences")
    if sweep_hits:
        reasons.append(f"new collisions in {sweep_hits}/{len(sweeps)} sampled joint sweep cases")
    for key, label in (("stands", "standing"), ("weight_shift_ok", "weight shift"),
                       ("single_support_ok", "single support")):
        if verdict.get(key) is not True:
            reasons.append(f"{label} simulation has not passed")
    return {
        "status": "blocked" if reasons else "verified_in_model",
        "neutral_collision_pairs": neutral,
        "joint_sweep_cases": len(sweeps),
        "joint_sweep_cases_with_new_collisions": sweep_hits,
        "simulation": {key: verdict.get(key) for key in ("stands", "weight_shift_ok", "single_support_ok")},
        "visual_gate": visual.get("gate"),
        "connectivity": {"pass": conn.get("pass"), "joint_min_gaps_mm": {j["joint"]: j["min_gap_mm"] for j in conn.get("joints", [])}, "floating_parts": len(conn.get("floating", [])), "unreached_links": conn.get("components_unreached")},
        "interference_tolerance_mm3": 100,
        "measured_joint_limits_deg": {k: v.get("measured") for k, v in checks.get("measured_limits", {}).items()},
        "reasons": reasons,
        "scope": "Software evidence only; no physical build or hardware validation",
    }


if __name__ == "__main__":
    result = evaluate()
    (HERE / "status.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
