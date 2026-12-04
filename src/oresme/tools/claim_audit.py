"""Audit of agent-authored behaviour claims (free-form circuit requests).

Why: in the circ1 lab the design agent wrote its own bench AND its own claims, and passed with claims that cannot fail: `.meas ... param 12`
(a constant), a claim that the 12 V source reads >= 12 V, a stall threshold 'measured' from an ideal current source it had injected itself.
This module flags such claims so the gate can refuse them. It is structural (names, sources, constants), not a proof of meaningful claims."""
from __future__ import annotations

import json
import re

_NUM = re.compile(r"^[\s+\-*/().eE0-9a-zA-Z_]*$")


def _meas_defs(analysis: list) -> dict[str, str]:
    out = {}
    for a in analysis or []:
        m = re.match(r"\s*\.meas\w*\s+\w+\s+(\w+)\s+(.*)$", a, re.I)
        if m:
            out[m.group(1).lower()] = m.group(2).strip()
    return out


def _is_const_expr(expr: str) -> bool:
    """`param 12`, `param '2*6'`, `param 1.8` - a measure with no node/branch reference computes nothing."""
    m = re.match(r"param\s+(.*)$", expr, re.I)
    if not m:
        return False
    e = m.group(1).strip().strip("'\"{}")
    return not re.search(r"[vi]\s*\(|@|[a-df-hj-zA-DF-HJ-Z_]\w*\(", e) and not re.search(r"\b(?!e\d)[a-zA-Z_]\w*\b", re.sub(r"\d+(\.\d*)?(e[+-]?\d+)?[a-z]*", "", e, flags=re.I)) \
        or bool(re.fullmatch(r"[\d.\s+\-*/()eE]+", e))


def source_nets(circuit: dict) -> dict[str, str]:
    """net -> source ref for nets FORCED by an independent source whose other pin is ground (an echo of the stimulus)."""
    parts = {p["ref"]: p for p in circuit["parts"]}
    out = {}
    for net, pins in circuit["nets"].items():
        if net in ("GND", "0"):
            continue
        for pr in pins:
            ref, _, num = pr.partition(".")
            p = parts.get(ref)
            if p and p["lib"] in ("Simulation_SPICE:VDC", "Simulation_SPICE:VSIN") and num == "1":
                other = next((n for n, ps in circuit["nets"].items() if f"{ref}.2" in ps), "")
                if other in ("GND", "0"):
                    out[net] = ref
    return out


def audit(circuit: dict, analysis: list, claims: list[tuple[str, str, float]]) -> dict:
    """claims = [(metric, comparator, target)]. Returns {'tautologies': [(metric, why)], 'distinct': n_distinct_nontautological_metrics, 'bench_isrc': [refs]}."""
    defs = _meas_defs(analysis)
    echo = source_nets(circuit)
    parts = {p["ref"]: p for p in circuit["parts"]}
    taut, good = [], set()
    for metric, _cmp, _t in claims:
        why = ""
        mm = re.match(r"op:v\((\w+)\)$", metric, re.I)
        if metric.startswith("sim:"):
            d = defs.get(metric[4:].lower(), "")
            if _is_const_expr(d):
                why = f"'{metric}' is a .meas of a constant ({d}); it measures nothing"
            else:
                vm = re.search(r"\bv\((\w+)\)", d, re.I)
                if vm and vm.group(1) in echo and not re.search(r"\b(max|min|pp|avg|rms)\b.*\bv\((?!%s)" % vm.group(1), d, re.I):
                    why = f"'{metric}' measures v({vm.group(1)}), which is forced by source {echo[vm.group(1)]} (an echo of the stimulus)"
        elif mm and mm.group(1) in echo:
            why = f"'{metric}' is the net forced by source {echo[mm.group(1)]}: a claim on the stimulus itself cannot fail"
        elif (mi := re.match(r"op:isrc\((\w+)\)$", metric, re.I)) and parts.get(mi.group(1), {}).get("lib") == "Simulation_SPICE:IDC":
            why = f"'{metric}' reads back the ideal current source {mi.group(1)} you set; it cannot fail"
        if why:
            taut.append((metric, why))
        else:
            good.add(metric)
    isrc = [p["ref"] for p in circuit["parts"] if p["lib"] == "Simulation_SPICE:IDC"]
    return {"tautologies": taut, "distinct": len(good), "bench_isrc": isrc}


# ---- plausibility of simulated figures (ideal-model artifacts, absurd redundancy, board growth) ----
RIPPLE_FLOOR_V = 1e-6        # below this a switching converter's output ripple is numerical noise / ideal-model artifact
RIPPLE_FLOOR_FRAC = 1e-4     # 0.01 % of Vout, applied when no capacitor models ESR/ESL
MAX_PARALLEL_REGS = 2
MAX_IDENTICAL_STAGES = 2
AREA_GROWTH_LIMIT = 1.5


def _ripple_v(metric: str, value: float):
    m = metric.lower()
    if "ripple" not in m:
        return None
    if m.endswith("_mv") or "ripple_mv" in m or "ripple_rms_mv" in m:
        return abs(value) * 1e-3
    return abs(value)


def plausibility(circuit: dict | None, metrics: dict[str, float], vout: float | None = None, area0: float | None = None, area_limit: float | None = None) -> list[tuple[str, str]]:
    """Returns [(metric, why)] for figures that should not be believed: the harness downgrades each to 'assumed'. metric '' = a design-level flag.
    Structural/numeric screens, not proof of a good design."""
    out: list[tuple[str, str]] = []
    parts = (circuit or {}).get("parts", [])
    switching = any("Regulator_Switching" in p["lib"] for p in parts) or (any(p["lib"] == "Device:L" for p in parts) and any(p["lib"] == "Device:D" for p in parts))
    has_esr = any(re.search(r"esr|esl", json.dumps(p), re.I) for p in parts if "Device:C" in p["lib"] or p["lib"].endswith(":C"))
    for k, v in metrics.items():
        r = _ripple_v(k, v)
        if r is None:
            continue
        if switching and r < RIPPLE_FLOOR_V:
            out.append((k, f"ripple {r:.3g} V on a switching converter is below {RIPPLE_FLOOR_V:g} V: ideal-model artifact, not a credible figure"))
        elif switching and vout and not has_esr and r < RIPPLE_FLOOR_FRAC * abs(vout):
            out.append((k, f"ripple {r:.3g} V is below {RIPPLE_FLOOR_FRAC * 100:g} % of Vout with no capacitor ESR/ESL modelled: ideal-model artifact"))
    regs = [p for p in parts if p["lib"].startswith("Regulator_") and not p.get("bench")]
    if len(regs) > MAX_PARALLEL_REGS:
        out.append(("", f"{len(regs)} regulators/converters ({', '.join(p['ref'] for p in regs)}) for a single-rail brief: absurd redundancy (limit {MAX_PARALLEL_REGS})"))
    ind: dict[tuple, int] = {}
    for p in parts:
        if p["lib"] == "Device:L" and not p.get("bench"):
            ind[(p["lib"], str(p.get("value")))] = ind.get((p["lib"], str(p.get("value"))), 0) + 1
    for (_, val), n in ind.items():
        if n > MAX_IDENTICAL_STAGES:
            out.append(("", f"{n} identical inductors ({val}) = more than {MAX_IDENTICAL_STAGES} identical power stages for a single-rail brief"))
    area = metrics.get("board_area_mm2")
    if area is not None:
        if area_limit is not None and area > area_limit:
            out.append(("board_area_mm2", f"board area {area:.0f} mm2 exceeds the requirement {area_limit:.0f} mm2"))
        elif area0 and area > AREA_GROWTH_LIMIT * area0:
            out.append(("board_area_mm2", f"board area grew {area / area0:.2f}x ({area0:.0f} -> {area:.0f} mm2) since the first layout; limit {AREA_GROWTH_LIMIT}x"))
    return out
