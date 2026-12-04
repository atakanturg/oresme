"""Deterministic prompt quality scorer: specificity, measurable acceptance criteria, ambiguity, missing critical information (by object class)."""
from __future__ import annotations

import re

from .coach import BASE_WEIGHT, TOPICS, _WHY, detected, relevant_topics
from .intent import matched_objects

VAGUE = ["nice", "good", "cool", "awesome", "impressive", "amazing", "great", "best", "strong", "sturdy", "small", "big", "large", "compact", "light", "lightweight",
         "cheap", "fast", "simple", "robust", "some", "something", "stuff", "thing", "whatever", "fancy", "professional", "high quality", "modern", "smart", "pretty", "durable"]
_NUM_UNIT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mm|cm|m|in|inch|inches|kg|g|lbs?|n|kn|v|volts?|a|ma|mah|amps?|w|watts?|hz|khz|rpm|deg|°|c|ml|l|%|ohm|nm|n·m|min|h|hours?|days?|s)\b", re.I)
_ACCEPT = re.compile(r"\b(?:must|should|needs? to|has to|at least|at most|no more than|less than|under|over|up to|within|max(?:imum)?|min(?:imum)?|holds?|supports?|lasts?|survives?|without|no supports|fits?|can (?:do|carry|lift|hold))\b|[<>]=?|±", re.I)


def prompt_quality(prompt: str) -> dict:
    low = prompt.lower()
    words = re.findall(r"[a-z0-9']+", low)
    n_units = len(_NUM_UNIT.findall(prompt))
    spec = min(1.0, n_units / 4)                                   # four unit-bearing numbers = fully specified
    acc_hits = len(_ACCEPT.findall(prompt))
    accept = min(1.0, (acc_hits and 0.4 + 0.2 * (acc_hits - 1)) * (1 if n_units else 0.5) if acc_hits else 0.0)
    amb = [w for w in VAGUE if re.search(rf"\b{re.escape(w)}\b", low)]
    amb += [m.group(0) for m in re.finditer(r"\b\w+ or \w+\b", low) if m.group(0) not in amb][:2]
    topics = relevant_topics(prompt)
    have = detected(prompt)
    missing = sorted(((t, w) for t, w in topics.items() if t not in have), key=lambda x: -x[1])
    tot = sum(topics.values()) or 1.0
    coverage = 1 - sum(w for _, w in missing) / tot
    length_pen = 0.1 if len(words) < 4 else 0
    score = 100 * (0.25 * spec + 0.2 * accept + 0.55 * coverage) - 4 * min(len(amb), 4) - 100 * length_pen
    score = max(0, min(100, round(score)))
    imps: list[str] = []
    for t, w in missing[:3]:
        imps.append(f"State {TOPICS[t][0].lower()}: {_WHY[t]}")
    if len(imps) < 3 and accept < 0.5:
        imps.append("Add a measurable pass/fail criterion (for example 'holds 5 kg', 'fits in 100 x 60 mm', 'runs 30 days').")
    if len(imps) < 3 and amb:
        imps.append(f"Replace vague words ({', '.join(amb[:3])}) with numbers or concrete examples.")
    if len(imps) < 3 and spec < 0.5:
        imps.append("Give numbers with units (mm, kg, V, mA) for the dimensions and loads you care about.")
    return {"score": score, "specificity": round(spec, 2), "acceptance": round(accept, 2), "coverage": round(coverage, 2), "ambiguity": amb,
            "missing_critical": [t for t, _ in missing], "objects": matched_objects(prompt), "top_improvements": imps[:3]}
