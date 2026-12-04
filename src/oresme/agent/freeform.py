"""Free-form electronics requests: the gates the HARNESS adds around the agent-authored bench (claim integrity, object-class checklist,
hand-calculation cross-checks). One implementation used by the tool box (status/finish) and by the delivery report, so both agree."""
from __future__ import annotations

import ast
import json
import math

from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement
from oresme.tools.eseries import parse_value

_FUNCS = {"sqrt": math.sqrt, "log10": math.log10, "log": math.log, "exp": math.exp, "sin": math.sin, "cos": math.cos, "atan": math.atan, "abs": abs,
          "min": min, "max": max, "db": lambda x: 20 * math.log10(x), "pi": math.pi}


def eval_expr(expr: str, names: dict[str, float]) -> float:
    """Whitelisted arithmetic: numbers, + - * / ** unary, parentheses, the functions above and the names given (part refs). Nothing else."""
    tree = ast.parse(expr, mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
            if abs(b) > 12:
                raise ValueError("exponent too large")
            return a ** b
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        if isinstance(n, ast.Name):
            if n.id in names:
                return names[n.id]
            if n.id == "pi":
                return math.pi
            raise ValueError(f"unknown name {n.id!r}; available: part refs {sorted(names)[:30]}")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and callable(_FUNCS[n.func.id]) and not n.keywords:
            return float(_FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise ValueError("expression not allowed (numbers, part refs, + - * / **, sqrt log10 log exp sin cos atan abs min max db pi)")
    return ev(tree)


def part_values(circuit: dict) -> dict[str, float]:
    out = {}
    for p in circuit["parts"]:
        try:
            out[p["ref"]] = parse_value(str(p.get("value", "")).split()[0])
        except Exception:
            import re
            m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(m?)A\b", str(p.get("value", "")))      # fuse "15A" / "250mA" -> amps
            if m:
                out[p["ref"]] = float(m.group(1)) * (1e-3 if m.group(2) else 1.0)
    return out


def is_freeform(st) -> bool:
    return st.spec.discipline == "electronics" and not st.spec.sim and all(r.id.startswith("CLAIM-") for r in st.spec.requirements)


def current_xchecks(st) -> list[dict]:
    h = st.design_hash()
    return [x for x in getattr(st, "xchecks", []) if x["hash"] == h]


def extras(st) -> tuple[list[Requirement], list[Measurement]]:
    """(requirements, measurements) the harness adds for a free-form circuit: E-BEH-1, E-CLAIM-1/2, E-CHK-1, E-XCHK-1."""
    reqs: list[Requirement] = []
    ms: list[Measurement] = []
    k = sum(r.id.startswith("CLAIM-") for r in st.spec.requirements)
    reqs.append(Requirement("E-BEH-1", "free-form design states >=1 simulated behaviour claim from the request", "behaviour_claims", ">=", 1))
    ms.append(Measurement("behaviour_claims", float(k), Evidence.CALCULATED, "claims registered via claim"))
    try:
        d = json.loads(st.script) if st.script else None
    except (ValueError, TypeError):
        d = None
    if not d:
        return reqs, ms
    from oresme.tools.circ_checklist import run as chk_run
    from oresme.tools.claim_audit import audit
    cl = [(r.metric, r.comparator, r.target) for r in st.spec.requirements if r.id.startswith("CLAIM-")]
    a = audit(d["circuit"], d.get("analysis", []), cl)
    ck = chk_run(d["circuit"], st.spec.objective)
    need = 2 if ck["classes"] else 1       # a recognised circuit class has several behaviours to prove; a one-off request may have just one
    reqs += [Requirement("E-CLAIM-1", "no behaviour claim is a tautology (constant .meas, stimulus echo, readback of an ideal test source)", "claim_tautologies", "==", 0),
             Requirement("E-CLAIM-2", f"at least {need} distinct non-tautological behaviour metric(s) claimed", "claim_distinct_metrics", ">=", need)]
    ms += [Measurement("claim_tautologies", float(len(a["tautologies"])), Evidence.CALCULATED, "; ".join(w for _, w in a["tautologies"]) or "none"),
           Measurement("claim_distinct_metrics", float(a["distinct"]), Evidence.CALCULATED, "claim_audit")]
    if ck["classes"]:
        reqs.append(Requirement("E-CHK-1", "object-class checklist satisfied (" + ", ".join(ck["classes"]) + ")", "chk_missing", "==", 0))
        ms.append(Measurement("chk_missing", float(len(ck["missing"])), Evidence.CALCULATED,
                              "; ".join(f"{c}:{i} ({t})" for c, i, t in ck["missing"]) or f"{ck['checked']} items present"))
        xs = current_xchecks(st)
        reqs += [Requirement("E-XCHK-1", "at least one hand-calculation cross-check of the simulation (xcheck tool) for this circuit class", "xcheck_count", ">=", 1),
                 Requirement("E-XCHK-2", "every hand-calculation agrees with the simulation within its stated tolerance (<= 25 %)", "xcheck_fail", "==", 0)]
        ms += [Measurement("xcheck_count", float(len(xs)), Evidence.CALCULATED, "hand calc vs simulation, current design"),
               Measurement("xcheck_fail", float(sum(not x["ok"] for x in xs)), Evidence.CALCULATED, "; ".join(f"{x['name']} {x['err_pct']:.1f}% > {x['tol']:g}%" for x in xs if not x["ok"]) or "none")]
    return reqs, ms
