"""Run explicit low tier raw-one-shot and harness arms with per-call accounting.

The raw arm receives the same specification and full tool reference but cannot
call the tools or iterate. Results are an n=1 exploratory comparison, not an
equal-budget agent comparison. ``max_input_tokens`` is a best-effort cumulative
stop checked between provider calls; a provider call can exceed it before usage
is reported, and Codex CLI exposes no hard per-request input-token cap here.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

from oresme.agent.runner import describe, run_agent
from oresme.calc.materials import get_material
from oresme.harness.spec import spec_from_dict
from oresme.providers import get_provider
from oresme.providers import codex
from oresme.providers.base import Message, ProviderError
from oresme.tools.cad import run_cad_script

from . import pipeline
from .contamination import audit, reference_tokens, sha256_file, sha256_tree
from .registry import Registry


def load_task_file(path: Path) -> pipeline.Task:
    path = path.expanduser().resolve()
    raw = json.loads(path.read_text())
    spec_raw = raw.get("spec", raw)
    for fixture in spec_raw.get("fixtures", []):
        fixture["step"] = str((path.parent / fixture["step"]).resolve())
    return pipeline.Task(raw.get("id", path.parent.name), raw, spec_from_dict(spec_raw), path)


class BudgetExceeded(ProviderError):
    """Stop before starting another model call when the input-token budget is exhausted."""


class _BudgetProvider:
    def __init__(self, provider, max_input_tokens: int, call_reserve: int = 16000):
        self.provider = provider
        self.max_input_tokens = max_input_tokens
        self.call_reserve = call_reserve

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def complete(self, messages):
        used = _usage_totals(getattr(self.provider, "calls", []))["input_tokens"]
        if used >= self.max_input_tokens or (getattr(self.provider, "calls", []) and used + self.call_reserve > self.max_input_tokens):
            raise BudgetExceeded(f"input-token budget reached ({used}/{self.max_input_tokens}); stopped before another model call")
        return self.provider.complete(messages)


def _raw_system(spec) -> str:
    from oresme.agent.compact import compact_docs
    robot_contract = ("This task has harness-owned robot pose cases: include a complete `ROBOT = {...}` dictionary in the same CAD script. "
                      "Use links with the exact labels in the built CAD, a single rooted joint tree, and specify link mass properties or CAD `solid` indices; "
                      "include the fixed joint limits and a tip. The executor writes this to robot.json for the same independent scorer. "
                      if getattr(spec, "pose_cases", None) else "")
    return ("You are a text completion inside an external Python executor. Tool names are not native Codex tools. "
            "Return one JSON object with one string field named artifact. For an electronics design, artifact contains "
            "the complete JSON object accepted as set_circuit's circuit argument. For mechanical work, artifact contains "
            "the complete Python script accepted as set_design's script argument, assigning the final build123d Shape "
            "to result. " + robot_contract + "Return no tools or prose. This is one shot with no execution, feedback, or revision.\n\n"
            + compact_docs(spec))


def _write_raw(text: str, task: pipeline.Task, project: Path) -> Path:
    delivery = project / "deliverable"
    delivery.mkdir(parents=True)
    (delivery / "RAW_RESPONSE.txt").write_text(text)
    try:
        response = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError("response is not the required JSON object with an artifact string") from e
    if not isinstance(response, dict) or set(response) != {"artifact"} or not isinstance(response["artifact"], str):
        raise ValueError("response must contain exactly one string field named artifact")
    artifact_text = response["artifact"]
    if task.spec.discipline == "electronics":
        data = json.loads(artifact_text)
        circuit = data.get("circuit", data)
        if not isinstance(circuit, dict):
            raise ValueError("response JSON does not contain a circuit object")
        target = delivery / "design.json"
        target.write_text(json.dumps({"circuit": circuit, "analysis": [], "probes": {}}, indent=2))
        return target
    script = artifact_text
    cad_dir = project / "raw_cad"
    result = run_cad_script(script, cad_dir, get_material(task.spec.material).density_g_cm3,
                            fixtures=task.spec.fixtures)
    target = delivery / "design.step"
    shutil.copy2(result.step_path, target)
    # Scoring reads the same sidecars as normal agent delivery from beside STEP.
    for name in ("mech.json", "robot.json", "parts.json", "frame.json", "sizing.json"):
        sidecar = result.step_path.with_name(name)
        if sidecar.exists():
            shutil.copy2(sidecar, delivery / name)
    return target


def _usage_totals(calls: list[dict]) -> dict:
    keys = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")
    totals = {key: 0 for key in keys}
    for call in calls:
        usage = call.get("usage") or {}
        for key in keys:
            value = usage.get(key)
            if isinstance(value, (int, float)):
                totals[key] += value
    totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]
    return totals


def _score(task: pipeline.Task, artifact: Path, delivery: Path, arm_dir: Path) -> dict:
    card, advisories = pipeline._score_built(f"{task.id}:{artifact.parent.parent.name}", artifact, task.spec,
                                             arm_dir / "score")
    return {"scorecard": card.__dict__, "advisories": advisories}


def run_arm(task: pipeline.Task, arm: str, out: Path, model: str = "gpt-6-luna", max_steps: int = 12,
            provider=None, timeout: float = 180, on_event=None, compact: bool = True,
            max_input_tokens: int = 150000) -> dict:
    if arm not in {"raw", "harness"}:
        raise ValueError("arm must be raw or harness")
    arm_dir = out / f"{task.id}-{arm}"
    if arm_dir.exists():
        raise FileExistsError(f"result directory already exists: {arm_dir}")
    arm_dir.mkdir(parents=True)
    schema = codex.LOWTIER_TOOL_SCHEMA if arm == "harness" else codex.LOWTIER_ARTIFACT_SCHEMA
    trace_path = arm_dir / "provider_calls.live.json"
    p = provider or get_provider("codex", model=model, timeout=timeout, isolated=True,
                                output_schema=schema, trace_path=trace_path)
    # Keep mock/test providers injectable, while the real Codex provider gets the
    # schema and live checkpoint path at construction above.
    budget_provider = _BudgetProvider(p, max_input_tokens)
    source_sha_before = sha256_tree(pipeline.SRC)
    events: list[str] = []
    started = time.monotonic()
    design_error = None
    provider_error = None
    budget_error = None
    agent_delivered = None
    artifact = arm_dir / "deliverable" / ("design.json" if task.spec.discipline == "electronics" else "design.step")
    try:
        leaks = audit({"brief": json.dumps(task.raw.get("spec", task.raw))}, _task_tokens(task))
        if leaks:
            raise ValueError(f"task specification leaks reference tokens: {[x.token for x in leaks]}")
        if arm == "harness":
            def report_event(message):
                events.append(message)
                print(f"[{arm}] {message}", flush=True)
                if on_event:
                    on_event(message)
            result = run_agent(task.spec, budget_provider, arm_dir, max_steps=max_steps, on_event=report_event, compact=compact)
            agent_delivered = bool(result.delivered)
            artifact = arm_dir / "deliverable" / ("design.json" if task.spec.discipline == "electronics" else "design.step")
        else:
            completion = budget_provider.complete([Message("system", _raw_system(task.spec)),
                                                   Message("user", describe(task.spec) + "\n\nReturn the complete design artifact now.")])
            events.append("one-shot response received")
            agent_delivered = None
            artifact = _write_raw(completion.text, task, arm_dir)
    except BudgetExceeded as e:
        budget_error = str(e)[:1000]
    except ProviderError as e:
        provider_error = f"{type(e).__name__}: {str(e)[:1000]}"
    except Exception as e:
        design_error = f"{type(e).__name__}: {str(e)[:1000]}"
    calls = list(getattr(p, "calls", []))
    (arm_dir / "events.json").write_text(json.dumps(events, indent=2))
    (arm_dir / "provider_calls.json").write_text(json.dumps(calls, indent=2))
    raw_transcript = [{"call": i, **call} for i, call in enumerate(calls)]
    (arm_dir / "provider_transcript.json").write_text(json.dumps(raw_transcript, indent=2))
    response_texts = []
    for call in calls:
        for event in call.get("events", []):
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                response_texts.append(item.get("text", ""))
    (arm_dir / "responses.json").write_text(json.dumps(response_texts, indent=2))
    measurements = None
    scorer_error = None
    candidate_artifact_error = None
    unsupported_material_choices = _unsupported_material_choices(task, artifact)
    if artifact.exists() and not unsupported_material_choices:
        try:
            measurements = _score(task, artifact, arm_dir / "deliverable", arm_dir)
            notes = (measurements.get("scorecard") or {}).get("notes", [])
            unscorable = next((n for n in notes if n.startswith("UNSCORABLE:")), None)
            if unscorable:
                candidate_artifact_error = unscorable
        except Exception as e:
            scorer_error = f"{type(e).__name__}: {str(e)[:1000]}"
    score_card = measurements.get("scorecard") if measurements else None
    independently_passed = bool(score_card and score_card.get("all_pass"))
    gate_delivered = agent_delivered if agent_delivered is not None else independently_passed
    tokens = _task_tokens(task)
    command_text = "\n".join(getattr(p, "activity", []))
    taints = audit({"events": json.dumps(calls), "commands": command_text,
                    "artifact": artifact.read_text(errors="replace") if artifact.suffix == ".json" and artifact.exists() else ""}, tokens)
    source_sha_after = sha256_tree(pipeline.SRC)
    source_changed = source_sha_before != source_sha_after
    usage_totals = _usage_totals(calls)
    if usage_totals["input_tokens"] > max_input_tokens and budget_error is None:
        budget_error = f"input-token budget exceeded ({usage_totals['input_tokens']}/{max_input_tokens})"
    clean_audit = not taints and not getattr(p, "activity", []) and bool(getattr(p, "isolated", False))
    eligible = bool(artifact.exists() and not provider_error and not design_error and not scorer_error
                    and not candidate_artifact_error and not unsupported_material_choices
                    and not budget_error and independently_passed and clean_audit and not source_changed)
    elapsed = time.monotonic() - started
    result = {
        "task": task.id, "task_sha": task.sha, "arm": arm, "model_requested": model,
        "provider_model_configured": getattr(p, "model", None),
        "model_server_reported": next((event.get("model") or (event.get("item") or {}).get("model")
                                        for call in calls for event in call.get("events", [])
                                        if event.get("model") or (event.get("item") or {}).get("model")), None),
        "effort_requested": getattr(p, "effort", None),
        "seed": None, "n": 1, "comparison_note": "raw is one-shot and tool-less; harness is iterative and tool-assisted; budgets are not equal",
        "max_steps": max_steps if arm == "harness" else 1, "wall_seconds": elapsed,
        "timeout_seconds": timeout, "calls": len(calls), "usage": usage_totals, "provider_error": provider_error,
        "budget_error": budget_error, "input_budget_tokens": max_input_tokens,
        "budget_scope": "best_effort_between_calls; one provider call can exceed the configured cap",
        "context_mode": "compact_external_executor" if compact else "full_transcript",
        "schema_mode": "tool_arguments_json" if arm == "harness" else "artifact_string",
        "design_error": design_error, "candidate_artifact_error": candidate_artifact_error,
        "scorer_error": scorer_error, "unsupported_material_choices": unsupported_material_choices,
        "artifact_produced": artifact.exists(), "gate_delivered": bool(gate_delivered),
        "independently_passed": independently_passed, "eligible": eligible,
        "eligibility_notes": (["provider error"] if provider_error else []) + (["design/artifact error"] if design_error else [])
                             + (["scorer error"] if scorer_error else []) + (["gate failed"] if not independently_passed else [])
                             + (["candidate artifact unscorable"] if candidate_artifact_error else [])
                             + (["independent scoring unsupported for agent-selected materials"] if unsupported_material_choices else [])
                             + (["input-token budget stop"] if budget_error else [])
                             + (["contamination audit failed"] if not clean_audit else []) + (["harness source changed during run"] if source_changed else []),
        "artifact": str(artifact.relative_to(out)), "artifact_sha": sha256_file(artifact) if artifact.exists() else None,
        "events": events, "provider_commands": list(getattr(p, "activity", [])),
        "isolated": bool(getattr(p, "isolated", False)), "contaminated": bool(taints),
        "contamination": [x.__dict__ for x in taints], "score": measurements,
        "harness_source_sha_before": source_sha_before, "harness_source_sha_after": source_sha_after,
        "harness_source_changed": source_changed,
    }
    (arm_dir / "result.json").write_text(json.dumps(result, indent=2))
    Registry(out / "registry.jsonl").append("lowtier", **{
        k: v for k, v in result.items() if k not in {"events", "provider_commands", "contamination", "score"}
    })
    return result


def _task_tokens(task: pipeline.Task) -> list[str]:
    ref = task.raw.get("reference") or {}
    files = [pipeline.LAB / "references" / f for f in ref.get("files", [])]
    hashes = [sha256_file(path) for path in files if path.is_file()]
    return reference_tokens(ref.get("id", ""), ref.get("name", ""), ref.get("urls", []), hashes,
                            [Path(f).name for f in ref.get("files", [])])


def _unsupported_material_choices(task: pipeline.Task, artifact: Path) -> list[str]:
    """Do not publish an independent pass when a chosen material is not replayed by the scorer."""
    if task.spec.discipline != "mechanical" or artifact.suffix.lower() != ".step":
        return []
    sidecar = artifact.parent / "materials.json"
    if not sidecar.exists():
        return []
    try:
        parts = json.loads(sidecar.read_text()).get("parts") or {}
    except (OSError, json.JSONDecodeError, AttributeError):
        return ["materials.json could not be read; independent material scoring is unavailable"]
    fixed = getattr(task.spec, "materials", {}) or {}
    changed = []
    for label, chosen in parts.items():
        expected = fixed.get(label, task.spec.material)
        if chosen != expected:
            changed.append(f"{label}: {chosen} (scorer only applies {expected})")
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oresme-lowtier")
    ap.add_argument("--task", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--max-input-tokens", type=int, default=150000,
                    help="best-effort cumulative stop between calls; a single provider call can exceed this cap")
    ap.add_argument("--compact", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--arm", choices=("raw", "harness", "both"), default="both")
    args = ap.parse_args(argv)
    import os
    os.environ["ORESME_CODEX_EFFORT"] = args.effort
    task = load_task_file(args.task)
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    arms = ("raw", "harness") if args.arm == "both" else (args.arm,)
    outcomes = []
    for arm in arms:
        outcomes.append(run_arm(task, arm, out, args.model, args.max_steps, timeout=args.timeout,
                                compact=args.compact, max_input_tokens=args.max_input_tokens))
    print(json.dumps({"task": task.id, "results": [{"arm": r["arm"], "artifact_produced": r["artifact_produced"],
                                                     "gate_delivered": r["gate_delivered"], "eligible": r["eligible"],
                                                     "provider_error": r["provider_error"], "design_error": r["design_error"],
                                                     "budget_error": r["budget_error"],
                                                     "candidate_artifact_error": r["candidate_artifact_error"],
                                                     "scorer_error": r["scorer_error"], "usage": r["usage"]} for r in outcomes]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
