"""Summarize low-tier raw-vs-harness runs without overstating comparisons.

Run with ``python -m oresme.lab.lowtier_report PATH [PATH ...]``. Paths may be
result.json files, individual arm directories, or directories containing runs.
The report is descriptive: the current runner uses n=1 and different
interaction/budget policies for raw and harness arms, so pass-rate differences
must not be described as causal harness uplift.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


ERROR_FIELDS = (
    "provider_error",
    "budget_error",
    "design_error",
    "candidate_artifact_error",
    "scorer_error",
)


def _result_files(paths: list[Path]) -> list[Path]:
    found: set[Path] = set()
    for source in paths:
        source = source.expanduser().resolve()
        if source.is_file() and source.name == "result.json":
            found.add(source)
        elif source.is_dir():
            found.update(source.rglob("result.json"))
    return sorted(found)


def _read(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("arm") not in {"raw", "harness"}:
        raise ValueError(f"not a low-tier arm result: {path}")
    data["_source"] = str(path)
    return data


def _status(run: dict[str, Any] | None) -> str:
    if run is None:
        return "missing"
    issues = _evidence_issues(run)
    if issues:
        return "INVALID EVIDENCE: " + "; ".join(issues)
    if run.get("independently_passed"):
        return "PASS"
    if run.get("eligible"):
        return "eligible, gate not passed"
    if not run.get("artifact_produced"):
        return "ERROR / no artifact" if any(run.get(k) for k in ERROR_FIELDS) else "no artifact"
    if run.get("candidate_artifact_error") or run.get("scorer_error"):
        return "UNSCORABLE"
    if run.get("provider_error") or run.get("design_error") or run.get("budget_error"):
        return "ERROR / incomplete"
    return "NOT PASSED"


def _evidence_issues(run: dict[str, Any]) -> list[str]:
    issues = []
    before, after = run.get("harness_source_sha_before"), run.get("harness_source_sha_after")
    if run.get("harness_source_changed") is True or (before and after and before != after):
        issues.append("harness source changed during run (tainted evidence)")
    usage = run.get("usage") or {}
    actual, budget = usage.get("input_tokens"), run.get("input_budget_tokens")
    if isinstance(actual, (int, float)) and isinstance(budget, (int, float)) and actual > budget:
        issues.append(f"BUDGET OVERRUN: observed input {actual} > configured {budget}")
    return issues


def _errors(run: dict[str, Any] | None) -> list[str]:
    if not run:
        return []
    out = _evidence_issues(run)
    for field in ERROR_FIELDS:
        value = run.get(field)
        if value:
            # Provider exceptions may contain full protocol transcripts. Keep
            # reports readable and avoid reproducing the raw transcript here.
            clean = " ".join(str(value).split())
            out.append(f"{field}: {clean[:240]}{'…' if len(clean) > 240 else ''}")
    notes = run.get("eligibility_notes") or []
    if notes and not out:
        out.extend(str(x) for x in notes[:3])
    return out


def _arm_summary(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if run is None:
        return None
    usage = run.get("usage") or {}
    return {
        "status": _status(run),
        "eligible": bool(run.get("eligible")),
        "independently_passed": bool(run.get("independently_passed")),
        "artifact_produced": bool(run.get("artifact_produced")),
        "calls": run.get("calls"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "input_budget_tokens": run.get("input_budget_tokens"),
        "budget_scope": run.get("budget_scope", "best-effort stop between calls; a provider call may exceed the configured cap"),
        "n": run.get("n"),
        "max_steps": run.get("max_steps"),
        "wall_seconds": run.get("wall_seconds"),
        "harness_source_changed": bool(run.get("harness_source_changed") or
                                        (run.get("harness_source_sha_before") and run.get("harness_source_sha_after") and
                                         run.get("harness_source_sha_before") != run.get("harness_source_sha_after"))),
        "evidence_issues": _evidence_issues(run),
        "errors": _errors(run),
        "result_path": run.get("_source"),
    }


def _comparison_note(raw: dict[str, Any] | None, harness: dict[str, Any] | None) -> str:
    if raw is None or harness is None:
        return "Incomplete pair; no raw-vs-harness comparison."
    invalid = []
    for label, run in (("raw", raw), ("harness", harness)):
        issues = _evidence_issues(run)
        if issues:
            invalid.append(label + ": " + "; ".join(issues))
    n_values = {raw.get("n"), harness.get("n")}
    budgets_differ = raw.get("input_budget_tokens") != harness.get("input_budget_tokens")
    policy_note = " ".join(str(raw.get("comparison_note") or harness.get("comparison_note") or "").split()).lower()
    unequal_policy = any(token in policy_note for token in ("not equal", "unequal", "different budgets"))
    if n_values == {1}:
        detail = "n=1 per arm"
        if budgets_differ or unequal_policy or raw.get("max_steps") != harness.get("max_steps"):
            detail += "; one-shot raw vs iterative/tool-assisted harness and/or unequal budgets"
        note = detail + "; observed outcomes only, no causal uplift conclusion."
    elif unequal_policy or budgets_differ or raw.get("max_steps") != harness.get("max_steps"):
        note = "Repeated runs exist, but arm policies/budgets differ; do not attribute the difference to harness uplift."
    else:
        note = "Matched metadata; evaluate uncertainty and task sampling before claiming uplift."
    if invalid:
        note += " Invalid benchmark evidence: " + " / ".join(invalid) + "."
    return note


def summarize(paths: list[Path]) -> dict[str, Any]:
    files = _result_files(paths)
    groups: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = {}
    for path in files:
        run = _read(path)
        # Group arms only within their immediate campaign directory, so a raw
        # run from one experiment is never paired with a harness run from another.
        campaign = str(path.parent.parent)
        key = (campaign, str(run.get("task", "unknown")), str(run.get("model_requested", "unknown")))
        arms = groups.setdefault(key, {})
        arm = run["arm"]
        previous = arms.get(arm)
        if previous is None or (run.get("wall_seconds") or 0) > (previous.get("wall_seconds") or 0):
            arms[arm] = run

    comparisons = []
    counts = {"pairs": 0, "valid_pairs": 0, "invalid_pairs": 0,
              "both_pass": 0, "harness_only_pass": 0, "raw_only_pass": 0,
              "neither_pass": 0, "incomplete": 0, "invalid_arms": 0,
              "source_changed_arms": 0, "budget_overrun_arms": 0}
    all_runs = [run for arms in groups.values() for run in arms.values()]
    for run in all_runs:
        issues = _evidence_issues(run)
        if issues:
            counts["invalid_arms"] += 1
        if any("source changed" in issue for issue in issues):
            counts["source_changed_arms"] += 1
        if any(issue.startswith("BUDGET OVERRUN") for issue in issues):
            counts["budget_overrun_arms"] += 1
    for (campaign, task, model), arms in sorted(groups.items()):
        raw, harness = arms.get("raw"), arms.get("harness")
        paired = raw is not None and harness is not None
        if paired:
            counts["pairs"] += 1
            invalid_pair = bool(_evidence_issues(raw) or _evidence_issues(harness))
            if invalid_pair:
                counts["invalid_pairs"] += 1
            else:
                counts["valid_pairs"] += 1
                rp, hp = bool(raw.get("independently_passed")), bool(harness.get("independently_passed"))
                if rp and hp:
                    counts["both_pass"] += 1
                elif hp:
                    counts["harness_only_pass"] += 1
                elif rp:
                    counts["raw_only_pass"] += 1
                else:
                    counts["neither_pass"] += 1
        else:
            counts["incomplete"] += 1
        comparisons.append({
            "campaign": Path(campaign).name,
            "task": task,
            "model": model,
            "raw": _arm_summary(raw),
            "harness": _arm_summary(harness),
            "comparison_note": _comparison_note(raw, harness),
        })

    if counts["pairs"] == 0:
        conclusion = "No complete raw/harness pairs found; no comparative conclusion."
    elif all(c["raw"] and c["harness"] and c["raw"]["n"] == 1 and c["harness"]["n"] == 1 for c in comparisons if c["raw"] and c["harness"]):
        conclusion = ("Observed exploratory results only. Every complete pair is n=1 per arm; the raw arm is one-shot/tool-less "
                      "while the harness arm is iterative/tool-assisted. No causal harness uplift can be inferred.")
    else:
        conclusion = "Report observed outcomes only; this summary does not establish causal harness uplift."
    if counts["invalid_arms"]:
        conclusion += (f" INVALID BENCHMARK EVIDENCE: {counts['invalid_arms']} arm result(s) were tainted or over budget "
                       f"({counts['source_changed_arms']} with source changes; {counts['budget_overrun_arms']} over budget). "
                       "Exclude those arm outcomes from model/harness effectiveness claims. A reported overrun means the "
                       "configured input budget was not a hard cap: usage exceeded it before the runner stopped further calls.")
    return {"schema": "oresme.lowtier-report.v1", "files_read": len(files), "counts": counts,
            "conclusion": conclusion, "comparisons": comparisons}


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Low-tier evaluation summary", "", report["conclusion"], "",
             "| campaign | task | model | raw | harness | tokens raw / harness | calls raw / harness | notes |",
             "|---|---|---|---|---|---:|---:|---|"]
    for row in report["comparisons"]:
        raw, harness = row["raw"], row["harness"]
        def val(arm: dict[str, Any] | None, key: str) -> str:
            return "—" if arm is None or arm.get(key) is None else str(arm[key])
        tokens = f"{val(raw, 'total_tokens')} / {val(harness, 'total_tokens')}"
        calls = f"{val(raw, 'calls')} / {val(harness, 'calls')}"
        note = row["comparison_note"].replace("|", "\\|")
        errors = []
        for label, arm in (("raw", raw), ("harness", harness)):
            if arm and arm["errors"]:
                errors.append(label + ": " + "; ".join(arm["errors"]))
        if errors:
            note += " " + " / ".join(errors)
        raw_status = raw["status"] if raw else "missing"
        harness_status = harness["status"] if harness else "missing"
        lines.append(f"| {row['campaign']} | {row['task']} | {row['model']} | {raw_status} | {harness_status} | {tokens} | {calls} | {note} |")
    counts = report["counts"]
    lines.extend(["", f"Pairs: {counts['pairs']} total; {counts['valid_pairs']} evidence-valid; {counts['invalid_pairs']} invalid-evidence; "
                  f"{counts['incomplete']} incomplete. Outcome bins below include valid-evidence pairs only.",
                  f"Valid-pair outcomes — both pass: {counts['both_pass']}; harness-only pass: {counts['harness_only_pass']}; "
                  f"raw-only pass: {counts['raw_only_pass']}; neither: {counts['neither_pass']}."])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="result.json, arm directory, or run directory")
    parser.add_argument("--out", type=Path, help="write Markdown to this path (JSON is written beside it)")
    args = parser.parse_args()
    report = summarize(args.paths)
    markdown = render_markdown(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(markdown)
        args.out.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    else:
        print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
