"""Model-facing visual critique loop: contact sheet + objective metrics -> structured critique -> concrete geometry edits -> re-render ->
compare metrics, capped iterations. Provider-agnostic: images are optional (a provider exposing `complete_with_images(messages, images)`
gets the sheet; otherwise the model sees metrics only). The critique can only propose edits; it can never assert a measured result."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from oresme.providers.base import Message
from oresme.tools.visual_review import render_text, review

RUBRIC = [
    ("silhouette", "Does the front/side silhouette read as the intended object at a glance (squint test)?"),
    ("proportion", "Are segment lengths, widths and head/body ratios plausible against the metrics table below?"),
    ("stance", "Is the pose/stance natural: feet, knees, arms, centre of mass over the support?"),
    ("joints", "Do joints look plausible: neck, shoulders, hips, knuckles; no blocky stubs or implausible pinches?"),
    ("surface_detail", "Is there enough surface detail (fillets, tapers, panel lines) or does it look like extruded blanks?"),
    ("material_read", "Do colours and finishes separate skin, structure, actuators and sensors sensibly?"),
]
CRITIQUE_SCHEMA = {
    "scores": {k: "integer 1-5 (1 = reads wrong, 5 = reads right)" for k, _ in RUBRIC},
    "worst_first": "<=3 short strings: what a human sees first as wrong",
    "edits": [{"part": "part name or pattern", "change": "concrete geometry edit with a number or ratio, <=140 chars",
               "metric": "id of the review metric it should move (e.g. foot_width) or null"}],
}
MAX_EDITS = 5


def build_prompt(rep: dict, has_image: bool) -> str:
    rows = [f"- {f['id']}: {f['value']} vs canon {f['expected']} ({f['dev']:+.0%}) [{f['severity']}]" for f in rep["findings"] if "dev" in f]
    other = [f"- {f['msg']}" for f in rep["findings"] if "dev" not in f]
    img = "The attached contact sheet shows studio views, exploded/cut views and grey orthographic silhouettes." if has_image else \
        "No image is available: judge from the metrics only and say so in worst_first if that limits you."
    rub = "\n".join(f"- {k}: {q}" for k, q in RUBRIC)
    return (f"You are reviewing how a built {rep.get('class') or 'object'} LOOKS to a human, before delivery. {img}\n"
            f"Objective metrics (measured by software, treat as ground truth):\n" + "\n".join(rows + other) +
            f"\n\nRubric:\n{rub}\n\nReply with ONLY JSON of this shape:\n{json.dumps(CRITIQUE_SCHEMA)}\n"
            f"At most {MAX_EDITS} edits. Edits must be concrete geometry changes a CAD tool can make. Never claim a measured result or that something now passes.")


def parse_critique(text: str) -> tuple[dict, list[str]]:
    """(critique, rejected). Invalid scores/edits are dropped, never repaired."""
    rej: list[str] = []
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {"scores": {}, "worst_first": [], "edits": []}, ["unparseable critique"]
    scores = {k: int(v) for k, v in (d.get("scores") or {}).items() if k in dict(RUBRIC) and isinstance(v, (int, float)) and 1 <= v <= 5}
    edits = []
    for e in d.get("edits") or []:
        if isinstance(e, dict) and e.get("part") and isinstance(e.get("change"), str) and 0 < len(e["change"]) <= 160:
            if re.search(r"\b(now passes|is fixed|verified|measures?d? )\b", e["change"], re.I):
                rej.append(f"claims a result: {e['change'][:60]}")
                continue
            edits.append({"part": str(e["part"]), "change": e["change"], "metric": e.get("metric")})
        else:
            rej.append(f"malformed edit: {str(e)[:60]}")
    return {"scores": scores, "worst_first": [str(x) for x in (d.get("worst_first") or [])][:3], "edits": edits[:MAX_EDITS]}, rej


@dataclass
class Round:
    n: int
    report: dict
    critique: dict | None = None
    rejected: list[str] = field(default_factory=list)


def _ask(provider, prompt: str, sheet: str | None) -> str:
    msgs = [Message("user", prompt)]
    if sheet and hasattr(provider, "complete_with_images"):
        return provider.complete_with_images(msgs, [sheet]).text
    return provider.complete(msgs).text


def run_loop(step: str | Path, provider, apply_edits: Callable[[list[dict]], str | Path | None], out_dir: str | Path, max_iters: int = 3) -> list[Round]:
    """critique -> apply_edits(edits) returns the rebuilt STEP path (or None to stop) -> re-review. Stops when the gate passes, metrics stop
    improving (canon_score), the model proposes nothing, or max_iters. Returns every round so deltas can be reported."""
    rounds: list[Round] = []
    cur = step
    for n in range(1, max_iters + 1):
        rep = review(cur, Path(out_dir) / f"round{n}", render=True)
        rd = Round(n, rep)
        rounds.append(rd)
        if rep["gate"] == "pass":
            break
        if n > 1:
            prev = rounds[-2].report.get("canon_score")
            if prev is not None and rep.get("canon_score") is not None and rep["canon_score"] >= prev:
                break               # edits did not improve the objective score: stop rather than thrash
        sheet = rep.get("contact_sheet")
        text = _ask(provider, build_prompt(rep, bool(sheet and hasattr(provider, "complete_with_images"))), sheet)
        rd.critique, rd.rejected = parse_critique(text)
        if not rd.critique["edits"] or n == max_iters:
            break
        nxt = apply_edits(rd.critique["edits"])
        if not nxt:
            break
        cur = nxt
    return rounds


def deltas(rounds: list[Round]) -> str:
    out = []
    for a, b in zip(rounds, rounds[1:]):
        da = {f["id"]: f["dev"] for f in a.report["findings"] if "dev" in f}
        out += [f"round {a.n}->{b.n}: " + ", ".join(f"{f['id']} {da.get(f['id'], 0):+.0%}->{f['dev']:+.0%}" for f in b.report["findings"] if "dev" in f and abs(f["dev"] - da.get(f["id"], 0)) > 0.02) or "no change"]
    return "\n".join(out) or render_text(rounds[0].report)
