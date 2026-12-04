"""Hard-brief ladder (lab/prompts/hard/*.json): load briefs, turn one into a playbook spec dict, and grade a finished run's metrics
against the brief's machine-checkable acceptance list. No model is called; an unmeasured metric is a FAIL, never a pass."""
from __future__ import annotations

import json
from pathlib import Path

from .requirements import Requirement

HARD_DIR = Path(__file__).resolve().parents[3] / "lab" / "prompts" / "hard"


def load_briefs(d: Path = HARD_DIR) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]


def spec_dict(brief: dict) -> dict:
    """Spec dict for spec_from_dict: the brief's acceptance list becomes the requirements; the playbook block turns the approach gates on."""
    return dict(objective=brief["prompt"], discipline=brief["discipline"], requirements=[{**r, **({"tolerance": abs(r["target"]) * 0.05} if r["comparator"] == "==" and "tolerance" not in r else {})} for r in brief["acceptance"]], playbook=dict(brief["playbook"]))


def grade(brief: dict, metrics: dict[str, float]) -> dict:
    rows, ok = [], True
    for r in brief["acceptance"]:
        req = Requirement(r["id"], r["text"], r["metric"], r["comparator"], float(r["target"]), "", float(r.get("tolerance", 0.0 if r["comparator"] != "==" else abs(r["target"]) * 0.05)))
        v = metrics.get(r["metric"])
        st = "unmeasured" if v is None else ("pass" if req.satisfied_by(v) else "fail")
        ok &= st == "pass"
        rows.append((r["id"], st, v))
    return dict(id=brief["id"], passed=ok, rows=rows)


HARD_STEPS = 80      # step budget for hard briefs (40 was exhausted before layout/DRC/thermal ran in camp9)


_SRC = Path(__file__).resolve().parents[1]
_PREFIX_PRODUCED = ("sim:",)         # free-form .meas names the agent writes into its own simulate bench
_KNOWN_PREFIX = ("rate:", "pwr:")    # harness-fixed families: must be a declared metric


def unproduced_metrics(brief: dict) -> list[str]:
    """Acceptance metrics (without the @CASE suffix) that no tool in src/oresme records: the name must appear as a string literal in some module
    other than harness/spec.py. `sim:*` is accepted (agent-authored .meas); rate:/pwr: must be declared."""
    from .spec import METRICS
    srcs = [p.read_text() for p in _SRC.rglob("*.py") if p.name != "spec.py"]
    bad = []
    for r in brief["acceptance"]:
        base = r["metric"].partition("@")[0]
        if base.startswith(_PREFIX_PRODUCED):
            continue
        if base.startswith(_KNOWN_PREFIX):
            ok = base in METRICS
        else:
            ok = any(f'"{base}"' in s or f"'{base}'" in s for s in srcs)
        if not ok:
            bad.append(r["metric"])
    return bad
