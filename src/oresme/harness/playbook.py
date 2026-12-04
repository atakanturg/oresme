"""Approach playbook: teaches the agent HOW to attack a hard engineering task, enforced by artifacts the finish gate reads (not prose).

Four artifacts, all model-agnostic (plain tool calls, deterministic checks, no model in the judging path):
  1. CONCEPT MATRIX  (`concept` tool): >=3 alternatives, requirement-weighted scores, a hand calculation behind EACH alternative, a recorded rejection
     reason for every loser, an innovation record (contradiction, prior art, 'what makes it 10x simpler'). Design-writing tools refuse until it is valid.
  2. FIRST-PRINCIPLES BACKERS (`backer` tool): per object class a required hand-calc set; each is compared with the model/sim metric within a tolerance.
     A missing backer fails the gate; a backer that disagrees DOWNGRADES the compared metric to 'assumed' so no requirement on it can pass.
  3. WEAKEST-LINK REFINEMENT (`weakest` tool): ranked lowest-margin / least-evidenced / most-complex-joint report; the gate demands one iteration that
     targets the top item, with a diminishing-returns stop rule.
  4. Enabled per spec via `attach()`; the hard-brief ladder (lab/prompts/hard) declares its classes.
Honest limit: these prove the agent did the engineering reasoning in checkable form and that independent arithmetic agrees with the model. They do not prove
the reasoning is deep, the scores are fair, or the design is right; a determined agent can still write plausible nonsense inputs."""
from __future__ import annotations

import ast
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .requirements import Evidence, Requirement
from .validation import Measurement, validate

MIN_ALTS, MIN_CRITERIA, DIMINISH = 3, 3, 0.05
GATED_TOOLS = {"set_design", "set_circuit", "set_frame", "set_robot"}    # design-writing tools that need a valid concept first
REF_DIR = Path(__file__).resolve().parents[3] / "lab" / "references"


@dataclass(frozen=True)
class Backer:
    id: str
    text: str
    metrics: str          # regex of model/sim metric names this hand calculation may be compared with
    hint: str             # formula the agent should use
    tol: float = 25.0


_TQ, _ST, _TH, _PW, _BW = r"torque|margin|gear|advantage|force", r"stress|safety_factor|_sf|deflection|buckling", r"temp|thermal", r"efficiency|power|loss|current|vout|vin|op:|sim:|mc:|ripple", r"bw|f3db|cutoff|gain|crossover|phase|sim:|stab:|freq"
BACKERS: dict[str, list[Backer]] = {
    "gearbox": [Backer("GB-TORQUE", "output torque = motor torque x ratio x efficiency", _TQ, "T_out = T_motor*ratio*eta"),
                Backer("GB-TOOTH", "tooth bending stress (Lewis/AGMA) vs allowable", _ST, "sigma = Ft/(b*m*Y), Ft = 2T/d"),
                Backer("GB-THERMAL", "loss power -> steady temperature rise", _TH, "dT = P_loss/(h*A)")],
    "arm": [Backer("ARM-GRAV", "static gravity torque at the shoulder incl. payload", _TQ, "T = sum(m_i*g*x_i) + m_payload*g*reach"),
            Backer("ARM-DEFL", "link tip deflection (cantilever)", _ST, "d = F*L^3/(3*E*I)"),
            Backer("ARM-MOTOR", "joint torque vs motor stall torque x ratio (margin)", _TQ, "margin = T_avail/(T_req*SF)")],
    "hand": [Backer("HAND-TENDON", "tendon tension = joint torque / moment arm", _TQ, "F = tau/r"),
             Backer("HAND-GRIP", "fingertip force from actuator force and moment-arm ratio", _TQ, "F_tip = F_tendon*r/L"),
             Backer("HAND-STRESS", "phalanx bending stress at the pulley/joint", _ST, "sigma = M*c/I")],
    "gait": [Backer("GAIT-STATIC", "COM inside support polygon: static stability margin", r"margin|balance|com|stab", "margin = min distance(COM, polygon edge)"),
             Backer("GAIT-LEG-TORQUE", "static hip/knee torque at the worst stance pose", _TQ, "tau = m*g*horizontal offset"),
             Backer("GAIT-POWER", "mechanical power budget per leg vs supply", _PW, "P = tau*omega summed over joints")],
    "psu": [Backer("PSU-POWER", "input power = output power / efficiency; loss budget", _PW, "Pin = Vout*Iout/eta"),
            Backer("PSU-RIPPLE", "inductor ripple current / output ripple", _PW, "dI = Vout*(1-D)/(L*f)"),
            Backer("PSU-THERMAL", "junction temperature = ambient + loss x theta", _TH, "Tj = Ta + P*theta_ja")],
    "amplifier": [Backer("AMP-GAIN", "midband gain from the resistor network / gm", _BW, "A = -gm*Rc || RL, or 1+Rf/Rg"),
                  Backer("AMP-BW", "-3 dB bandwidth from the dominant RC / GBW/gain", _BW, "f = 1/(2*pi*R*C)"),
                  Backer("AMP-BIAS", "DC operating point (Q current, headroom)", _PW, "Ic = (Vb-0.65)/Re")],
    "lamp": [Backer("LAMP-LED", "LED current from series resistor / driver", _PW, "I = (Vs-Vf)/R"),
             Backer("LAMP-THERMAL", "dissipated power -> temperature at the LED/driver", _TH, "dT = P*R_th"),
             Backer("LAMP-STAB", "tip-over moment vs restoring moment of the base", r"margin|stab|torque|mass|com|force", "M_restoring = m*g*half_base")],
    "enclosure": [Backer("ENC-FIT", "component-to-wall clearance stack-up (worst case)", r"stack|gap|clearance|interference|fit", "c = wall_in - (part + sum tol)"),
                  Backer("ENC-THERMAL", "natural-convection dissipation vs internal power", _TH, "dT = P/(h*A_surface)"),
                  Backer("ENC-WALL", "wall/snap-fit stress at the design load", _ST, "sigma = M*c/I")],
}
ALIASES = {"buck": "psu", "supply": "psu", "regulator": "psu", "converter": "psu", "planetary": "gearbox", "gear": "gearbox", "reducer": "gearbox",
           "manipulator": "arm", "finger": "hand", "gripper": "hand", "tendon": "hand", "hexapod": "gait", "biped": "gait", "walking": "gait", "balanc": "gait",
           "legged": "gait", "leg ": "gait", "amp ": "amplifier", "preamp": "amplifier", "op-amp": "amplifier", "box": "enclosure", "case": "enclosure", "housing": "enclosure",
           "light": "lamp", "led": "lamp"}


def classify(objective: str) -> list[str]:
    """Object classes named in a request (keyword match on the class names and aliases)."""
    low = re.sub(r"\bhand[- ]?(calc|written|made|check|derived|comput|held|off|over|book)\w*", " ", objective.lower()) + " "  # "hand-calculated" is not the hand class
    out = [c for c in BACKERS if re.search(rf"\b{c}", low)]
    out += [c for a, c in ALIASES.items() if a in low and c not in out]
    return out


def attach(spec, classes: list[str] | None = None, concept: bool = True, refine: bool = True) -> bool:
    """Turn the playbook on for a spec (idempotent). Returns True if any class applies."""
    cl = [c for c in (classes if classes is not None else classify(spec.objective)) if c in BACKERS]
    if not cl and not concept:
        return False
    spec.playbook = {"classes": list(dict.fromkeys(cl)), "concept": bool(concept), "refine": bool(refine)}
    return True


def prompt_text(spec) -> str:
    """Approach prose injected into the agent's first message; the artifacts below are what the gate actually checks."""
    pb = getattr(spec, "playbook", None)
    if not pb:
        return ""
    t = ["\nAPPROACH PLAYBOOK (enforced by the finish gate; each step leaves an artifact):"]
    if pb.get("concept"):
        t.append("1. CONCEPT FIRST. Design-writing tools (set_design/set_circuit/set_frame/set_robot) are refused until you record `concept`: "
                 f">={MIN_CRITERIA} weighted criteria taken from the requirements; >={MIN_ALTS} genuinely different alternatives (different mechanism/topology, not a size change), "
                 "each scored 0-10 per criterion AND backed by one hand calculation {expr, inputs}; the chosen one must top the weighted total (or give an override_reason); "
                 "every loser needs a rejection reason naming the criterion it lost on. Add `innovation`: the main CONTRADICTION (improving X worsens Y) and the principle used to resolve it "
                 "(segmentation, merging, nesting, preload, symmetry, local quality, inversion, prior action); `prior_art` (names of lab/references designs or 'ext:<source>'); "
                 "and `simpler`: what would make this 10x simpler or stronger, and whether you adopted it.")
    for c in pb.get("classes", []):
        t.append(f"2. BACKERS for {c}: " + "; ".join(f"{b.id} ({b.text}; e.g. {b.hint})" for b in BACKERS[c])
                 + ". Call `backer {id, expr, inputs, metric, tol_pct}` with independent arithmetic over YOUR design inputs and the model/sim metric it must match. "
                   "A missing backer blocks finish; a disagreeing one downgrades that metric to 'assumed' (its requirements then cannot pass) until you fix the model or the hand calc.")
    if pb.get("refine"):
        t.append("3. REFINE. After the checks pass, call `weakest {}`: it ranks the lowest-margin requirement, the least-evidenced claim and the most complex joint. "
                 f"Make one change aimed at the top item, re-verify, call `weakest` again; finish needs that iteration unless the margin gain is < {DIMINISH:.0%} (diminishing returns) or all margins are comfortable.")
    t.append("4. MEASURE EVERYTHING BEFORE FINISH. Layout/DRC/connectivity/thermal requirements are gated like the simulation ones: run `erc`, `simulate`, then `layout` (and the thermal evidence) "
             "before `finish`; `weakest` and a failed `finish` list every unmeasured requirement with the tool to call. Backers recorded earlier carry over to a changed design while their metric is unchanged within tolerance.")
    t.append("Do not fuse parts into one blob, do not echo a requirement as its own measurement, and give every joint a mate that assembles.")
    return "\n".join(t)


# ---------------------------------------------------------------- concept matrix
def _calc(c: dict) -> tuple[float | None, str]:
    from oresme.agent.freeform import eval_expr
    expr, inputs = c.get("expr"), c.get("inputs")
    if not isinstance(expr, str) or not isinstance(inputs, dict) or not inputs:
        return None, "needs {expr, inputs{name: number}} with at least one input"
    try:
        names = {str(k): float(v) for k, v in inputs.items()}
        used = {n.id for n in ast.walk(ast.parse(expr, mode="eval")) if isinstance(n, ast.Name)}
        if not used & set(names):
            return None, "expression uses none of its inputs (a literal restates a claim, it does not calculate)"
        v = eval_expr(expr, names)
    except (ValueError, TypeError, ZeroDivisionError, SyntaxError, OverflowError) as e:
        return None, str(e)[:80]
    return (v, "") if math.isfinite(v) else (None, "not finite")


def concept_defects(c: dict | None) -> list[str]:
    """Structural audit of the concept matrix; [] means valid. Never judges the engineering, only that the reasoning is present and consistent."""
    if not c:
        return ["no concept matrix recorded (call `concept` before any design-writing tool)"]
    d: list[str] = []
    crit = {str(x.get("name")): x.get("weight") for x in c.get("criteria", []) if isinstance(x, dict)}
    if len(crit) < MIN_CRITERIA or any(not isinstance(w, (int, float)) or w <= 0 for w in crit.values()):
        d.append(f"need >= {MIN_CRITERIA} criteria with positive numeric weights")
    alts = [a for a in c.get("alternatives", []) if isinstance(a, dict)]
    names = [str(a.get("name", "")).strip().lower() for a in alts]
    if len(alts) < MIN_ALTS or len(set(names)) < len(names) or "" in names:
        d.append(f"need >= {MIN_ALTS} alternatives with distinct names")
    totals: dict[str, float] = {}
    for a in alts:
        n = str(a.get("name"))
        sc = a.get("scores") or {}
        if not crit or set(sc) != set(crit) or any(not isinstance(v, (int, float)) or not 0 <= v <= 10 for v in sc.values()):
            d.append(f"{n}: scores must cover exactly the criteria, each 0-10")
        else:
            totals[n] = sum(float(crit[k]) * float(sc[k]) for k in crit) / (sum(crit.values()) or 1)
        v, why = _calc(a.get("calc") or {})
        if v is None:
            d.append(f"{n}: hand calculation invalid: {why}")
        if len(str(a.get("summary", ""))) < 20:
            d.append(f"{n}: summary of the mechanism/topology required (>= 20 chars)")
    if len(totals) >= 2 and max(totals.values()) - min(totals.values()) < 1e-9:
        d.append("all alternatives score identically (no real decision was made)")
    ch = str(c.get("chosen", ""))
    if ch not in totals:
        d.append("`chosen` must name one of the alternatives")
    elif totals[ch] < max(totals.values()) - 1e-9 and len(str(c.get("override_reason", ""))) < 30:
        d.append(f"chosen '{ch}' does not have the top weighted score ({max(totals, key=totals.get)}); give an override_reason (>= 30 chars)")
    for a in alts:
        if str(a.get("name")) != ch and len(str(a.get("rejected_reason", ""))) < 15:
            d.append(f"{a.get('name')}: rejection reason required (>= 15 chars, name the criterion lost)")
    inv = c.get("innovation") or {}
    if len(str(inv.get("contradiction", ""))) < 20 or len(str(inv.get("principle", ""))) < 5:
        d.append("innovation: state the contradiction (improving X worsens Y) and the principle used")
    if len(str(inv.get("simpler", ""))) < 20:
        d.append("innovation: say what would make this 10x simpler/stronger and whether it was adopted")
    pa = inv.get("prior_art") or []
    known = {p.name.lower() for p in REF_DIR.iterdir()} if REF_DIR.exists() else set()
    if not pa or not all(isinstance(p, str) and (p.startswith("ext:") and len(p) > 8 or any(k in p.lower() or p.lower() in k for k in known)) for p in pa):
        d.append("innovation: prior_art needs >= 1 entry, each a lab/references design name or 'ext:<source>'")
    return d


def concept_gate_message(st, tool: str) -> str | None:
    pb = getattr(st.spec, "playbook", None)
    if not pb or not pb.get("concept") or tool not in GATED_TOOLS:
        return None
    d = concept_defects(getattr(st, "concept", None))
    return None if not d else "refused by the approach playbook: record a valid `concept` first. " + "; ".join(d[:6])


# ---------------------------------------------------------------- backers
def required_backers(spec) -> list[Backer]:
    pb = getattr(spec, "playbook", None) or {}
    return [b for c in pb.get("classes", []) for b in BACKERS[c]]


def current_backers(st) -> list[dict]:
    """Backers valid for the current design: recorded on it, or carried forward from an earlier design when the metric they compare is unchanged
    within tolerance (re-compared against the new metric value). Stale = the metric moved beyond tolerance or is no longer measured."""
    h = st.design_hash()
    allb = getattr(st, "backers", [])
    out = {b["id"]: b for b in allb if b["hash"] == h}
    have = {m.metric: m.value for m in st.current_measurements() if m.evidence != Evidence.ASSUMED}
    for b in reversed(allb):                       # newest recording first
        if b["id"] in out or b["hash"] == h or b["metric"] not in have:
            continue
        cur, old = have[b["metric"]], b["sim"]
        if abs(cur - old) > b["tol"] / 100.0 * max(abs(old), 1e-12):
            continue                               # metric moved beyond tolerance: stale
        err = abs(cur - b["calc"]) / max(abs(b["calc"]), 1e-12) * 100.0
        out[b["id"]] = {**b, "sim": cur, "err_pct": err, "ok": err <= b["tol"], "hash": h, "carried": True}
    return list(out.values())


def record_backer(st, bid: str, expr: str, inputs: dict, metric: str, tol_pct: float = 15.0) -> str:
    req = {b.id: b for b in required_backers(st.spec)}
    if bid not in req:
        return f"error: unknown backer {bid!r}; required: {sorted(req)}"
    b = req[bid]
    v, why = _calc({"expr": expr, "inputs": inputs})
    if v is None:
        return f"backer rejected: {why}"
    have = {m.metric: m for m in st.current_measurements() if m.evidence != Evidence.ASSUMED}
    if metric not in have:
        return f"error: {metric!r} is not a current measurement; run the tool that produces it. Available: {sorted(have)[:25]}"
    if not re.search(b.metrics, metric, re.I):
        return f"backer rejected: {bid} checks a quantity of kind /{b.metrics}/; {metric!r} is not that kind"
    sim = have[metric].value
    if any(abs(float(x) - sim) <= 1e-9 * max(1.0, abs(sim)) for x in inputs.values()):
        return "backer rejected: an input equals the model value (echo); derive the hand calc from design inputs, not from the result"
    tol = min(max(float(tol_pct), 0.1), b.tol)
    err = abs(sim - v) / max(abs(v), 1e-12) * 100.0
    h = st.design_hash()
    st.backers = [x for x in getattr(st, "backers", []) if not (x["id"] == bid and x["hash"] == h)] + [
        dict(id=bid, expr=expr, inputs=inputs, calc=v, metric=metric, sim=sim, err_pct=err, tol=tol, ok=err <= tol, hash=h)]
    return (f"backer {bid}: hand calc {expr} = {v:.6g}; model {metric} = {sim:.6g}; difference {err:.2f} % ({'OK' if err <= tol else 'EXCEEDS'} {tol:g} %)"
            + ("" if err <= tol else f". Claims on {metric} are DOWNGRADED to 'assumed' until the model and hand calc agree."))


# ---------------------------------------------------------------- weakest link
_EV_RANK = {Evidence.ASSUMED: 0, Evidence.NEEDS_PHYSICAL_TEST: 0, Evidence.NEEDS_CERTIFICATION: 0, Evidence.CALCULATED: 1, Evidence.SIMULATED: 2}


def margin(r: Requirement, v: float) -> float:
    s = max(abs(r.target), 1e-9)
    if r.comparator in ("<=", "<"):
        return (r.target + r.tolerance - v) / s
    if r.comparator in (">=", ">"):
        return (v - (r.target - r.tolerance)) / s
    return -abs(v - r.target) / s + r.tolerance / s


def joint_complexity(script: str) -> list[tuple[str, float]]:
    """Complexity of each declared MECH joint: type weight + loop membership + fan-out of its child + range."""
    try:
        tree = ast.parse(script or "")
        mech = next(ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "MECH" for t in n.targets))
    except Exception:
        return []
    js = mech.get("joints", [])
    loops = {x for lp in mech.get("loops", []) for x in (lp.get("a"), lp.get("b"))}
    w = {"revolute": 1.0, "prismatic": 1.0, "gear": 2.0, "belt": 2.0}
    out = []
    for j in js:
        rng = j.get("range") or [0, 0]
        s = w.get(j.get("type"), 1.5) + (1.5 if j.get("child") in loops or j.get("parent") in loops else 0) \
            + 0.5 * sum(1 for k in js if k.get("parent") == j.get("child")) + abs(rng[-1] - rng[0]) / 180.0
        out.append((str(j.get("name")), round(s, 2)))
    return sorted(out, key=lambda x: -x[1])


def weakest_link(st) -> dict:
    """Ranked report on the current design, computed WITHOUT the playbook's own P-* requirements."""
    from .rules import gate_requirements
    ms = st.current_measurements()
    have = {m.metric for m in ms}
    reqs = [r for r in st.spec.requirements if not r.id.startswith("P-")] + [r for r in gate_requirements(st.spec) if r.metric in have]
    rep = validate(reqs, ms)
    rows = []
    backed = {b["metric"] for b in current_backers(st) if b["ok"]}
    for f in rep.findings:
        r, m = f.requirement, f.measurement
        mg = margin(r, m.value) if m and f.status != "unmeasured" else -1.0
        rows.append(dict(id=r.id, metric=r.metric, margin=mg, evidence=(m.evidence.value if m else "none"), status=f.status,
                         rank_ev=(_EV_RANK[m.evidence] if m else -1) + (0.5 if r.metric in backed else 0)))
    low = sorted(rows, key=lambda x: x["margin"])
    weak_ev = sorted(rows, key=lambda x: (x["rank_ev"], x["margin"]))
    joints = joint_complexity(st.script)
    top = low[0] if low else None
    return dict(min_margin=top["margin"] if top else 0.0, lowest_margin=low[:3], least_evidenced=weak_ev[:3], complex_joints=joints[:3],
                target=(top["id"] if top else None), target_metric=(top["metric"] if top else None), target_margin=(top["margin"] if top else 0.0), rows=rows)


_TOOL_FOR = [(r"drc|unconnected|track|decap|board|pcb", "layout (needs erc passed and simulate run first)"),
             (r"temp|junction|thermal|tj", "no dedicated tool: simulate (rate:* regulator junction stress) plus a PSU-THERMAL backer; if the metric still shows no measurement say so in the report"),
             (r"sim:|ripple|efficiency|vout", "simulate"), (r"connectivity|erc|pin", "erc")]


def unmeasured_hint(st) -> str:
    """Requirements with no current measurement and the tool that would produce each (shown at weakest/finish so layout/DRC/thermal are not skipped)."""
    have = {m.metric for m in st.current_measurements()}
    rows = []
    for r in st.spec.requirements:
        if r.id.startswith("P-") or r.metric in have:
            continue
        tool = next((t for rx, t in _TOOL_FOR if re.search(rx, r.metric, re.I)), "the tool that produces it")
        rows.append(f"{r.id} {r.metric}: call {tool}")
    return ("UNMEASURED requirements (finish cannot pass until measured): " + "; ".join(rows)) if rows else ""


def render_weakest(w: dict) -> str:
    L = ["WEAKEST-LINK REPORT (ranked; your next change must target #1 of the first list):",
         "lowest margin: " + "; ".join(f"{x['id']} {x['metric']} margin {x['margin']:+.2f} [{x['status']}]" for x in w["lowest_margin"]),
         "least evidenced: " + "; ".join(f"{x['id']} {x['evidence']}{'' if x['rank_ev'] % 1 else ' (no backer)'}" for x in w["least_evidenced"]),
         "most complex joint: " + (", ".join(f"{n} ({s})" for n, s in w["complex_joints"]) or "none declared")]
    return "\n".join(L)


def log_weakest(st, w: dict) -> str:
    h = st.design_hash()
    log = [e for e in getattr(st, "refine_log", []) if e["hash"] != h] + [dict(hash=h, min_margin=w["min_margin"], target=w["target"], metric=w["target_metric"], tmargin=w["target_margin"],
                                                                            margins={r["id"]: r["margin"] for r in w["rows"]})]
    st.refine_log = log
    return f"iteration {len(log)} logged (min margin {w['min_margin']:+.2f})." + (" Stop rule: " + stop_reason(log) if stop_reason(log) else "")


def stop_reason(log: list[dict]) -> str:
    if not log:
        return ""
    if log[-1]["min_margin"] >= 0.5:
        return "all margins comfortable (>= 50 %); no further refinement required."
    if len(log) >= 5:
        return "iteration cap (5) reached."
    if len(log) >= 2 and abs(log[-1]["min_margin"] - log[-2]["min_margin"]) < DIMINISH and log[-1]["min_margin"] >= log[-2]["min_margin"] - 1e-12:
        return f"diminishing returns (min margin changed < {DIMINISH:.0%})."
    return ""


def refine_defects(st) -> list[str]:
    log = getattr(st, "refine_log", [])
    h = st.design_hash()
    if not log or log[-1]["hash"] != h:
        return ["run `weakest` on the current design"]
    if stop_reason(log):
        return []
    if len(log) < 2:
        return [f"no refinement iteration yet: change the design to improve {log[-1]['target']} ({log[-1]['metric']}), re-verify, run `weakest` again"]
    prev, cur = log[-2], log[-1]
    if cur["margins"].get(prev["target"], -9) <= prev["tmargin"] + 1e-9:
        return [f"the last change did not improve the targeted weakest link {prev['target']} ({prev['tmargin']:+.2f} -> {cur['margins'].get(prev['target'], float('nan')):+.2f}); try another approach"]
    return []


# ---------------------------------------------------------------- gate wiring
def extras(st, reqs: list[Requirement], ms: list[Measurement]) -> tuple[list[Requirement], list[Measurement]]:
    """Add the playbook's P-* gate requirements and apply claim downgrades. Returns new (reqs, ms)."""
    pb = getattr(st.spec, "playbook", None)
    if not pb:
        return reqs, ms
    new_r, new_m = [], []
    if pb.get("concept"):
        d = concept_defects(getattr(st, "concept", None))
        new_r.append(Requirement("P-CON-1", "valid concept matrix: >=3 scored alternatives each hand-calc backed, rejection reasons, innovation record", "concept_defects", "==", 0))
        new_m.append(Measurement("concept_defects", float(len(d)), Evidence.CALCULATED, "; ".join(d[:4]) or "valid"))
    req = required_backers(st.spec)
    if req:
        cur = {b["id"]: b for b in current_backers(st)}
        missing = [b.id for b in req if b.id not in cur]
        bad = [b for b in cur.values() if not b["ok"]]
        new_r += [Requirement("P-BACK-1", "every required first-principles backer for the object class is computed on the current design", "backers_missing", "==", 0),
                  Requirement("P-BACK-2", "every hand calculation agrees with the model within tolerance", "backers_failed", "==", 0)]
        new_m += [Measurement("backers_missing", float(len(missing)), Evidence.CALCULATED, "missing: " + ", ".join(missing) if missing else "all present"),
                  Measurement("backers_failed", float(len(bad)), Evidence.CALCULATED, "; ".join(f"{b['id']} {b['err_pct']:.1f}% > {b['tol']:g}% on {b['metric']}" for b in bad) or "none")]
        down = {b["metric"] for b in bad}
        ms = [Measurement(m.metric, m.value, Evidence.ASSUMED, m.source + " [DOWNGRADED: hand-calc backer disagrees]") if m.metric in down else m for m in ms]
    ms, flags = _plausibility_downgrade(st, ms)
    if flags:
        new_r.append(Requirement("P-PLAUS-1", "no implausible simulated figure / absurd redundancy / board growth", "plausibility_flags", "==", 0))
        new_m.append(Measurement("plausibility_flags", float(len(flags)), Evidence.CALCULATED, "; ".join(flags)[:600]))
    if pb.get("refine"):
        d = refine_defects(st)
        new_r.append(Requirement("P-REF-1", "weakest-link refinement iteration done (or stop rule reached)", "refine_open", "==", 0))
        new_m.append(Measurement("refine_open", float(len(d)), Evidence.CALCULATED, "; ".join(d) or "done"))
    return reqs + new_r, ms + new_m


def _plausibility_downgrade(st, ms):
    """Downgrade implausible figures (claim_audit.plausibility) to 'assumed' and return the flags. Needs a circuit script; otherwise a no-op."""
    try:
        circ = json.loads(st.script)["circuit"]
    except (TypeError, ValueError, KeyError, AttributeError):
        return ms, []
    from oresme.tools import claim_audit as ca
    vals = {m.metric: m.value for m in ms}
    area = vals.get("board_area_mm2")
    if area is not None and getattr(st, "_area0", None) is None:
        st._area0 = area
    lim = next((r.target for r in st.spec.requirements if r.metric == "board_area_mm2" and r.comparator in ("<=", "<")), None)
    vout = next((r.target for r in st.spec.requirements if "vout" in r.metric.lower() and r.comparator == "=="), None)
    flags = ca.plausibility(circ, vals, vout, getattr(st, "_area0", None), lim)
    bad = {k for k, _ in flags if k}
    ms = [Measurement(m.metric, m.value, Evidence.ASSUMED, m.source + " [DOWNGRADED: implausible]") if m.metric in bad else m for m in ms]
    return ms, [f"{k or 'design'}: {w}" for k, w in flags]


def render_artifacts(st) -> list[str]:
    """Markdown lines for the delivery report."""
    pb = getattr(st.spec, "playbook", None)
    if not pb:
        return []
    L = ["\n## Approach playbook artifacts\n"]
    c = getattr(st, "concept", None) or {}
    for a in c.get("alternatives", []):
        L.append(f"- concept {'CHOSEN' if a.get('name') == c.get('chosen') else 'rejected'}: {a.get('name')}: {a.get('rejected_reason', '') or 'selected'}")
    L += [f"- backer {b['id']}: `{b['expr']}` = {b['calc']:.5g} vs {b['metric']} {b['sim']:.5g} ({b['err_pct']:.1f} %, {'ok' if b['ok'] else 'EXCEEDED'})" for b in current_backers(st)]
    L += [f"- refinement {i + 1}: min margin {e['min_margin']:+.2f}, target {e['target']}" for i, e in enumerate(getattr(st, "refine_log", []))]
    L.append("Limits: artifacts show the reasoning is present and consistent with the model, not that it is correct or deep.")
    return L
