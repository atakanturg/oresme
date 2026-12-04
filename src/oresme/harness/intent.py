"""Intent compiler: a vague prompt -> a validated, provenance-tagged Brief, via any Provider.

One model call proposes the brief (optionally a second critiques it). Everything that makes the brief trustworthy is
deterministic code: schema validation, de-duplication, number provenance checks (no invented numbers), sanity bounds,
mapping onto harness METRICS (leftovers become manual_checks), the question cap and default injection from defaults.json."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from oresme.providers.base import Message, Provider, ProviderError

from .spec import METRICS, PER_ACTUATOR, PER_FRAME, PER_MACHINE, PER_BUCKLING, PER_LOAD_CASE, PER_MODAL, PER_MOTION, PER_PAIR, PER_POSE, PER_THERMAL

DEFAULTS_PATH = Path(__file__).with_name("defaults.json")
DISCIPLINES = ("mechanical", "electronics", "mechatronic", "print")
PROVENANCE = ("user_stated", "inferred", "domain_default")
MAX_QUESTIONS = 3
_PER_CASE = PER_ACTUATOR | PER_MACHINE | PER_BUCKLING | PER_LOAD_CASE | PER_MODAL | PER_POSE | PER_PAIR | PER_THERMAL | PER_MOTION | PER_FRAME
_COMPARATORS = ("<=", ">=", "<", ">", "==")


def load_defaults() -> dict:
    d = json.loads(DEFAULTS_PATH.read_text())
    extra = DEFAULTS_PATH.with_name("defaults_circuits.json")      # circ1: electronics object classes with structural checklists (additive)
    if extra.exists():
        e = json.loads(extra.read_text())
        for k, v in e.get("objects", {}).items():
            d["objects"].setdefault(k, v)
        for k, v in e.get("extend", {}).items():
            if k in d["objects"]:
                d["objects"][k].update(v)
    return d


@dataclass
class Brief:
    prompt: str = ""
    goal: str = ""
    disciplines: list[str] = field(default_factory=list)
    subsystems: list[dict] = field(default_factory=list)       # {name, discipline, role, depends_on[]}
    interfaces: list[dict] = field(default_factory=list)       # {a, b, kind, detail}
    requirements: list[dict] = field(default_factory=list)     # {id,text,provenance,rationale|source, metric?,comparator?,target?,unit?,subsystem?}
    manual_checks: list[dict] = field(default_factory=list)    # {text, reason}
    assumptions: list[str] = field(default_factory=list)
    open_questions: list[dict] = field(default_factory=list)   # {question, default, why}
    answers: list[dict] = field(default_factory=list)          # {question, answer, source: user|default}
    constraints: dict = field(default_factory=dict)
    success_criteria: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    needs_physical_test: bool = True
    work_plan: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)          # what post-processing changed, and why
    cases: list[dict] = field(default_factory=list)            # harness-owned cases synthesized by code: {kind,id,case,reqs,provenance,source,basis,subsystem?}
    spec_fields: dict = field(default_factory=dict)            # harness-owned spec fields (process, sheet_thickness_mm, draft_deg, service_temp_c...)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Brief":
        known = Brief.__dataclass_fields__
        return Brief(**{k: v for k, v in d.items() if k in known})


PROMPT = f"""You turn a vague hardware request into a design brief. Reply with ONLY one JSON object:
{{"goal":"one sentence","disciplines":["mechanical|electronics|mechatronic|print"],
 "subsystems":[{{"name":"","discipline":"mechanical|electronics|print","role":"","depends_on":["other subsystem name"]}}],
 "interfaces":[{{"a":"subsystem","b":"subsystem","kind":"fit|mount|clearance|electrical","detail":""}}],
 "requirements":[{{"text":"","subsystem":"","provenance":"user_stated|inferred|domain_default","rationale":"(inferred) why",
   "source":"(domain_default) key like desk_lamp.height_mm","metric":"optional, one of the measurable metrics","comparator":"<=|>=|==","target":0}}],
 "assumptions":[""],"open_questions":[{{"question":"","default":"proposed answer","why":"how it changes the design"}}],
 "constraints":{{"size":"","mass":"","budget":"","process":"","material":""}},"success_criteria":["measurable where possible"],
 "risks":[""],"needs_physical_test":true,"work_plan":["ordered stages"]}}
Rules: a numeric target is allowed ONLY if the user stated it (provenance user_stated) or it is a typical value you cite from the
defaults table (provenance domain_default, source = a key in it). Otherwise give the requirement WITHOUT metric/target.
Inferred items need a rationale. At most 3 open_questions, only ones that would materially change the design, most important first.
For a vague or "impressive" request for a product, subsystems must name the REAL components (housing, fasteners, bearings, actuators, cable routes,
mounting features), never the plainest geometry that would satisfy the words. Split into subsystems only when the object really has separate mechanical/electronic parts. Measurable metrics: {sorted(METRICS)}.
Defaults table keys: DEFAULT_KEYS"""

CRITIQUE_PROMPT = """Review this design brief for the user's request. Reply with ONLY a JSON object
{"missing_subsystems":[""],"unjustified_numbers":["requirement id"],"extra_questions":[]}. Be brief; do not add new numbers."""


def default_keys(defaults: dict | None = None) -> dict[str, dict]:
    d = defaults or load_defaults()
    return {f"{o}.{p}": v for o, od in d["objects"].items() for p, v in od["params"].items()}


def matched_objects(prompt: str, defaults: dict | None = None) -> list[str]:
    d = defaults or load_defaults()
    low = prompt.lower()
    objs = d["objects"]
    hit = {o for o, od in objs.items() if any(re.search(rf"\b{re.escape(a)}s?\b", low) for a in od["aliases"]) or any(re.search(p, low) for p in od.get("patterns", []))}
    for o in list(hit):   # a class may imply others it always needs (pet feeder -> motor driver, bench PSU -> enclosure)
        hit.update(i for i in objs[o].get("implies", []) if i in objs)
    return [o for o in objs if o in hit]


_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}


def prompt_numbers(prompt: str) -> set[float]:
    nums = {float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", prompt.replace(",", ""))}
    nums |= {float(v) for w, v in _WORDS.items() if re.search(rf"\b{w}\b", prompt.lower())}
    return nums


def number_in_prompt(target: float, nums: set[float]) -> bool:
    """True if target equals a prompt number up to unit scaling (cm/m/kg/inch) - i.e. the user implied it."""
    for n in nums:
        for k in (1, 10, 100, 1000, 0.1, 0.001, 25.4, 1 / 25.4):
            if abs(target - n * k) <= 1e-6 + 1e-3 * abs(target):
                return True
    return False


def _str(x) -> str:
    return " ".join(str(x).split()) if x is not None else ""


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def _extract(reply: str) -> dict:
    m = re.search(r"\{.*\}", reply, re.S)
    if not m:
        raise ProviderError(f"no JSON object in reply: {reply[:200]}")
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ProviderError(f"brief is not valid JSON: {e}") from e
    if not isinstance(d, dict):
        raise ProviderError("brief JSON is not an object")
    return d


def _as_list(x) -> list:
    return x if isinstance(x, list) else ([] if x in (None, "") else [x])


def validate(raw: dict, prompt: str, defaults: dict | None = None, context: dict | None = None) -> Brief:
    """Deterministic post-processing. Never raises on a bad item: it repairs or demotes, and records why in warnings."""
    defaults = defaults or load_defaults()
    keys = default_keys(defaults)
    nums = prompt_numbers(prompt)
    b = Brief(prompt=prompt, goal=_str(raw.get("goal")) or _str(prompt))
    warn = b.warnings
    # disciplines + subsystems
    for d in _as_list(raw.get("disciplines")):
        d = _str(d).lower()
        if d in DISCIPLINES and d not in b.disciplines:
            b.disciplines.append(d)
    seen = set()
    for s in _as_list(raw.get("subsystems")):
        if not isinstance(s, dict) or not _str(s.get("name")):
            continue
        name = _str(s["name"])
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        dis = _str(s.get("discipline")).lower()
        if dis not in DISCIPLINES:
            warn.append(f"subsystem {name}: unknown discipline {dis!r} -> mechanical")
            dis = "mechanical"
        b.subsystems.append({"name": name, "discipline": dis, "role": _str(s.get("role")),
                             "depends_on": [_str(x) for x in _as_list(s.get("depends_on")) if _str(x)]})
    names = {s["name"].lower() for s in b.subsystems}
    for s in b.subsystems:
        s["depends_on"] = [x for x in s["depends_on"] if x.lower() in names and x.lower() != s["name"].lower()]
    for i in _as_list(raw.get("interfaces")):
        if isinstance(i, dict) and _str(i.get("a")).lower() in names and _str(i.get("b")).lower() in names:
            b.interfaces.append({"a": _str(i["a"]), "b": _str(i["b"]), "kind": _str(i.get("kind")) or "fit", "detail": _str(i.get("detail"))})
        elif isinstance(i, dict):
            warn.append(f"interface {i.get('a')}-{i.get('b')} dropped: references an unknown subsystem")
    if not b.disciplines:
        b.disciplines = sorted({s["discipline"] for s in b.subsystems}) or ["mechanical"]
    if len(set(b.disciplines)) > 1 and "mechatronic" not in b.disciplines:
        b.disciplines.append("mechatronic")
    # requirements
    seen_req: set = set()
    for r in _as_list(raw.get("requirements")):
        if not isinstance(r, dict) or not _str(r.get("text")):
            continue
        req = _check_requirement(r, prompt, nums, keys, names, b)
        sig = (_norm(req["text"]), req.get("metric"), req.get("comparator"), req.get("target"))
        key2 = (req.get("metric"), req.get("comparator"), req.get("target")) if req.get("metric") else sig
        if sig in seen_req or key2 in seen_req:
            continue
        seen_req.update({sig, key2})
        b.requirements.append(req)
    _inject_defaults(b, prompt, defaults, nums)
    _synthesize_cases(b, prompt, defaults)
    for n, r in enumerate(b.requirements, 1):
        r["id"] = f"B{n}"
    # manual checks: any requirement without a measurable mapping
    for r in b.requirements:
        if "metric" not in r:
            b.manual_checks.append({"text": r["text"], "reason": r.pop("_why", "no measurable harness metric")})
        r.pop("_why", None)
    b.assumptions = _dedupe([_str(a) for a in _as_list(raw.get("assumptions")) if _str(a)])
    for r in b.requirements:
        if r["provenance"] == "inferred":
            b.assumptions.append(f"{r['text']} (inferred: {r.get('rationale')})")
    b.assumptions = _dedupe(b.assumptions)
    # questions: at most 3, each needs a default so work never blocks
    qs, qseen = [], set()
    for q in _as_list(raw.get("open_questions")):
        if not isinstance(q, dict):
            continue
        text, dflt = _str(q.get("question")), _str(q.get("default"))
        if not text or _norm(text) in qseen:
            continue
        if not dflt:
            warn.append(f"question dropped (no proposed default): {text}")
            continue
        qseen.add(_norm(text))
        qs.append({"question": text, "default": dflt, "why": _str(q.get("why"))})
    if len(qs) > MAX_QUESTIONS:
        warn.append(f"{len(qs) - MAX_QUESTIONS} question(s) beyond the cap of {MAX_QUESTIONS} dropped; their defaults are assumptions")
        b.assumptions += [f"{q['question']} -> {q['default']} (unasked default)" for q in qs[MAX_QUESTIONS:]]
    b.open_questions = qs[:MAX_QUESTIONS]
    c = raw.get("constraints") if isinstance(raw.get("constraints"), dict) else {}
    b.constraints = {k: _str(c.get(k)) for k in ("size", "mass", "budget", "process", "material") if _str(c.get(k))}
    b.success_criteria = _dedupe([_str(x) for x in _as_list(raw.get("success_criteria")) if _str(x)])
    b.risks = _dedupe([_str(x) for x in _as_list(raw.get("risks")) if _str(x)])
    b.needs_physical_test = bool(raw.get("needs_physical_test", True))
    if any(w in prompt.lower() for w in ("lift", "load", "weight", "mains", "battery", "motor", "hot", "heat")):
        b.needs_physical_test = True
    b.work_plan = _dedupe([_str(x) for x in _as_list(raw.get("work_plan")) if _str(x)]) or [f"build {s['name']}" for s in b.subsystems] or ["build the part", "verify against requirements"]
    return b


def _dedupe(xs: list[str]) -> list[str]:
    out, seen = [], set()
    for x in xs:
        if _norm(x) not in seen:
            seen.add(_norm(x))
            out.append(x)
    return out


def _check_requirement(r: dict, prompt: str, nums: set[float], keys: dict, names: set, b: Brief) -> dict:
    out = {"text": _str(r["text"]), "provenance": _str(r.get("provenance")).lower()}
    if out["provenance"] not in PROVENANCE:
        b.warnings.append(f"{out['text']!r}: missing/unknown provenance -> inferred")
        out["provenance"] = "inferred"
    if _str(r.get("subsystem")).lower() in names:
        out["subsystem"] = _str(r["subsystem"])
    metric = _str(r.get("metric"))
    comp = _str(r.get("comparator"))
    try:
        target = float(r["target"]) if r.get("target") is not None and str(r.get("target")) != "" else None
    except (TypeError, ValueError):
        target = None
    prov = out["provenance"]
    if prov == "domain_default":
        key = _str(r.get("source"))
        if key not in keys:
            b.warnings.append(f"{out['text']!r}: domain_default source {key!r} is not in the defaults table -> number removed, kept as inferred")
            prov = out["provenance"] = "inferred"
            target = None
        else:
            out["source"] = f"defaults.json:{key} ({keys[key]['source']})"
            if target is not None and not keys[key]["min"] <= target <= keys[key]["max"]:
                b.warnings.append(f"{out['text']!r}: {target} outside default bounds [{keys[key]['min']}, {keys[key]['max']}] -> table value {keys[key]['value']} used")
                target = float(keys[key]["value"])
            if target is None and metric:
                target = float(keys[key]["value"])
    if prov == "inferred":
        out["rationale"] = _str(r.get("rationale")) or "no rationale given"
        if not _str(r.get("rationale")):
            b.warnings.append(f"{out['text']!r}: inferred without rationale")
    if prov == "user_stated" and target is not None and not number_in_prompt(target, nums):
        b.warnings.append(f"{out['text']!r}: number {target:g} is not in the prompt, so it is not user_stated -> number removed")
        target = None
        out["provenance"] = "inferred"
        out["rationale"] = "the user asked for this but gave no number"
    if out["provenance"] == "inferred" and target is not None and not number_in_prompt(target, nums):
        b.warnings.append(f"{out['text']!r}: invented number {target:g} removed (inferred values may not carry numbers the user did not imply)")
        target = None
        out["_why"] = "the user gave no number; a value must be chosen with you"
    # metric mapping + sanity bounds
    if metric and comp in _COMPARATORS and target is not None:
        base = metric.split("@")[0]
        lo_hi = load_defaults()["metric_bounds"].get(base)
        if base not in METRICS:
            out["_why"] = f"metric {metric!r} is not a harness metric"
        elif base in _PER_CASE and "@" not in metric:
            out["_why"] = f"{base} needs a harness-defined case (set during specification)"
            out["case_metric"] = base   # case synthesis may supply the case and upgrade this requirement
        elif lo_hi and not lo_hi[0] <= target <= lo_hi[1]:
            b.warnings.append(f"{out['text']!r}: {target:g} is outside sanity bounds {lo_hi} for {base}")
            out["_why"] = f"target {target:g} failed the sanity bound {lo_hi}"
        else:
            out.update(metric=metric, comparator=comp, target=target, unit=METRICS[base])
    elif target is not None:
        out["_why"] = "number has no valid metric/comparator"
        out["value_hint"] = target
    elif metric:
        out["_why"] = "no number to check against"
    return out


def _inject_defaults(b: Brief, prompt: str, defaults: dict, nums: set[float]) -> None:
    """Objects recognised in the prompt contribute their metric-bearing typical values, unless the user/LLM already covers the metric."""
    have = {r.get("metric") for r in b.requirements if r.get("metric")}
    for obj in matched_objects(prompt, defaults) + (["enclosure"] if "electronics" in b.disciplines and "mechanical" in b.disciplines else []):
        for p, v in defaults["objects"][obj]["params"].items():
            if v.get("metric") and v["metric"] not in have and v["metric"] not in _PER_CASE:
                have.add(v["metric"])
                cmp = ">=" if v["metric"] in ("min_wall_thickness_mm", "safety_factor", "reach_mm", "min_hole_diameter_mm") else "<="
                b.requirements.append({"text": f"{p.replace('_', ' ')} {cmp} {v['value']} {v['unit']}".strip(), "provenance": "domain_default",
                                       "source": f"defaults.json:{obj}.{p} ({v['source']})", "metric": v["metric"], "comparator": cmp,
                                       "target": float(v["value"]), "unit": METRICS[v["metric"]]})
                b.warnings.append(f"default injected: {obj}.{p} = {v['value']} {v['unit']}")


def _synthesize_cases(b: Brief, prompt: str, defaults: dict) -> None:
    """Deterministic: domain-default / user-stated parameters -> harness-owned cases + gated requirements (see cases.py)."""
    from . import cases as C
    objs = matched_objects(prompt, defaults) + (["enclosure"] if "electronics" in b.disciplines and "mechanical" in b.disciplines else [])
    objs = list(dict.fromkeys(objs))
    warn: list[str] = []
    res = C.synthesize(prompt, objs, defaults, warn, b.disciplines, "\n".join(r.get("text", "") for r in b.requirements if r.get("provenance") == "user_stated"))
    entries, manual, w2 = C.validate_entries(res["entries"], res["spec_fields"])
    b.warnings += warn + w2 + [f"case not synthesized: {w} ({why})" for w, why in res["skipped"]]
    b.manual_checks += manual
    mech = [s for s in b.subsystems if s["discipline"] in ("mechanical", "print", "mechatronic")] or []
    for e in entries:
        words = e.get("where") or []
        sub = next((s["name"] for s in mech if any(w in (s["name"] + " " + s["role"]).lower() for w in words)), mech[0]["name"] if mech else "")
        e["subsystem"] = sub
        for r in e["reqs"]:
            base = r["metric"].partition("@")[0]
            old = next((x for x in b.requirements if x.get("case_metric") == base and "metric" not in x and x["text"] != r["text"]), None)
            src = f"{e['source']} ({e['basis']})" if e["provenance"] == "domain_default" else None
            if old is not None:
                old.update(metric=r["metric"], comparator=r["comparator"], target=r["target"], unit=r["unit"], case=e["id"])
                old.pop("case_metric", None); old.pop("_why", None)
                b.warnings.append(f"case synthesized: {e['id']} measures {r['metric']} for requirement {old['text']!r}")
                continue
            b.requirements.append({"text": r["text"], "provenance": e["provenance"], **({"source": src} if src else {"rationale": f"stated in the request; {e['basis']}"}),
                                   "metric": r["metric"], "comparator": r["comparator"], "target": r["target"], "unit": r["unit"], "case": e["id"],
                                   **({"subsystem": sub} if sub else {})})
        b.warnings.append(f"case synthesized: {e['kind'][:-1] if e['kind'].endswith('s') else e['kind']} {e['id']} [{e['provenance']}] {e['basis']}")
    b.cases = [e for e in entries if e["kind"] != "spec_fields"] + [e for e in entries if e["kind"] == "spec_fields"]
    b.spec_fields = {**res["spec_fields"]}


def offline_raw(prompt: str, defaults: dict | None = None) -> dict:
    """Deterministic stand-in for the model's brief: subsystems, interfaces, questions and number-carrying manual checks that the matched
    object classes carry in defaults.json (`subsystems`, `interfaces`, `questions`, `manual`, `risks`, `disciplines`). Numbers come from
    cases.resolve_params (user-stated when in the prompt, else domain_default) and from `derive` expressions over them; no model, no invention."""
    from . import cases as C
    d = defaults or load_defaults()
    raw: dict = {"goal": _str(prompt), "disciplines": [], "subsystems": [], "interfaces": [], "requirements": [], "open_questions": [], "assumptions": [], "risks": [], "work_plan": []}
    for o in matched_objects(prompt, d):
        od = d["objects"][o]
        for dis in od.get("disciplines", []):
            if dis not in raw["disciplines"]:
                raw["disciplines"].append(dis)
        raw["subsystems"] += od.get("subsystems", [])
        raw["interfaces"] += od.get("interfaces", [])
        raw["risks"] += od.get("risks", [])
        raw["open_questions"] += od.get("questions", [])
        if od.get("manual"):
            vals = C.resolve_params(od["params"], prompt, [], o)
            env = {k: v["value"] for k, v in vals.items()}
            env.update({"pi": 3.141592653589793, "g": 9.81})
            for m in od["manual"]:
                try:
                    env2 = {**env, **{k: C._eval(x, env) for k, x in m.get("derive", {}).items()}}
                except (ValueError, KeyError, ZeroDivisionError):
                    continue
                raw["requirements"].append({"text": C._text(m["text"], env2), "provenance": "domain_default", "source": f"{o}.{m['src']}"})
    raw["assumptions"].append("compiled offline (no model): subsystems, questions and checks come from defaults.json object classes")
    return raw


def compile_offline(prompt: str, context: dict | None = None) -> Brief:
    """Brief without any provider call, from matched object classes (see offline_raw). Same validation/case synthesis as compile_intent."""
    defaults = load_defaults()
    return validate(offline_raw(prompt, defaults), prompt, defaults, context)


def compile_intent(prompt: str, provider: Provider | None = None, context: dict | None = None, critique: bool = False) -> Brief:
    """One provider call (two with critique=True); provider=None -> deterministic compile_offline. `context` may carry {'discipline': ..., 'notes': ...}."""
    if provider is None:
        return compile_offline(prompt, context)
    defaults = load_defaults()
    keys = default_keys(defaults)
    hint = [f"{k}={v['value']}{v['unit']}" for k, v in keys.items() if k.split(".")[0] in matched_objects(prompt, defaults)]
    system = PROMPT.replace("DEFAULT_KEYS", ", ".join(hint) or "(none matched; use none)")
    user = prompt + (f"\nContext: {json.dumps(context)}" if context else "")
    msgs = [Message("system", system), Message("user", user)]
    try:
        raw = _extract(provider.complete(msgs).text)
    except ProviderError as e:     # small models emit malformed JSON: one repair retry, then the deterministic compile (never a dead end)
        try:
            raw = _extract(provider.complete(msgs + [Message("user", f"Your previous reply was rejected: {e}. Reply with ONLY one valid JSON object, no prose, no trailing commas.")]).text)
        except ProviderError as e2:
            brief = compile_offline(prompt, context)
            brief.warnings.append(f"model brief unusable ({str(e2)[:120]}); brief compiled offline from matched object classes")
            return brief
    brief = validate(raw, prompt, defaults, context)
    if critique:
        try:
            c = _extract(provider.complete([Message("system", CRITIQUE_PROMPT), Message("user", json.dumps({"prompt": prompt, "brief": brief.to_dict()}))]).text)
        except ProviderError:
            c = {}
        for m in _as_list(c.get("missing_subsystems")):
            if _str(m):
                brief.warnings.append(f"critique: possibly missing subsystem {_str(m)!r} (not added automatically)")
        for rid in _as_list(c.get("unjustified_numbers")):
            for r in brief.requirements:
                if r["id"] == rid and r["provenance"] == "inferred":
                    r.pop("metric", None); r.pop("target", None)
        eq = [q for q in _as_list(c.get("extra_questions")) if isinstance(q, dict)]
        if eq and len(brief.open_questions) < MAX_QUESTIONS:
            brief.warnings.append("critique proposed extra questions; ignored (questions need a default and a design impact)")
    return brief


def needs_plan(prompt: str, threshold: int = 25) -> bool:
    """Default for `oresme new --plan`: short or number-free prompts are vague."""
    return len(prompt.split()) < threshold or not re.search(r"\d", prompt)


# ---- interaction modes ----
def resolve_questions(brief: Brief, mode: str, ask=None, on_event=print) -> Brief:
    """ask: show questions, Enter/y accepts the default, anything else is the user's answer. auto: accept defaults, loudly."""
    interactive = mode == "ask" and ask is not None
    for q in brief.open_questions:
        if interactive:
            a = ask(f"{q['question']}\n  default: {q['default']}  [Enter = accept] > ").strip()
            ans, src = (q["default"], "default") if a.lower() in ("", "y", "yes") else (a, "user")
        else:
            ans, src = q["default"], "default"
        brief.answers.append({"question": q["question"], "answer": ans, "source": src})
        if src == "default":
            brief.assumptions.append(f"{q['question']} -> {ans} (default accepted{'' if interactive else ' automatically'})")
    brief.open_questions = []
    brief.assumptions = _dedupe(brief.assumptions)
    if brief.assumptions and mode != "ask-quiet":
        on_event("ASSUMPTIONS made on your behalf (edit and re-run to change):")
        for a in brief.assumptions:
            on_event(f"  - {a}")
    return brief


def brief_to_objective(brief: Brief) -> str:
    """The enriched objective handed to specify_project: every number carries its provenance, nothing else is added."""
    lines = [brief.goal]
    owned = [r for r in brief.requirements if r.get("case")]
    for r in brief.requirements:
        if r.get("case"):
            continue
        if "target" in r:
            lines.append(f"- {r['text']} [{r['provenance']}]")
        else:
            lines.append(f"- {r['text']}")
    for a in brief.answers:
        lines.append(f"- {a['question']} -> {a['answer']} [{a['source']}]")
    if brief.constraints:
        lines.append("Constraints: " + "; ".join(f"{k}: {v}" for k, v in brief.constraints.items()))
    if owned:
        lines.append("Harness-owned checks already defined by the harness (do NOT define cases for these yourself): " + "; ".join(r["text"] for r in owned))
    lines.append(_detail_line(brief))
    lines.append("Do not add numbers beyond those above; put unmeasurable needs in manual_checks.")
    return "\n".join(lines)


def detail_checklist(b: Brief) -> list[tuple[str, dict]]:
    d = load_defaults()
    return [(o, d["objects"][o]["detail"]) for o in (b.spec_fields or {}).get("detail_objects", []) if o in d["objects"] and d["objects"][o].get("detail")]


def _detail_line(b: Brief) -> str:
    cl = detail_checklist(b)
    if not cl:
        return "Build what the real product is made of (housings, fasteners, fillets, cable routes, mounting features), not the plainest geometry."
    gate = b.spec_fields.get("detail_min")
    return ("Detail/realism (heuristic checklist, not a correctness claim"
            + (f"; GATED at detail_score >= {gate:g}" if gate is not None else "; advice only") + "): "
            + "; ".join(f"{o}: " + ", ".join(c["name"] for c in dd["must_include"]) for o, dd in cl)
            + ". Label each solid with what it is.")


def render_brief(b: Brief) -> str:
    o = [f"# Brief: {b.goal}", "", f"Original request: {b.prompt}", "", f"Disciplines: {', '.join(b.disciplines)}"]
    if b.subsystems:
        o += ["", "## Subsystems"] + [f"- **{s['name']}** ({s['discipline']}): {s['role']}" + (f" - needs {', '.join(s['depends_on'])}" if s["depends_on"] else "") for s in b.subsystems]
    if b.interfaces:
        o += ["", "## Interfaces"] + [f"- {i['a']} <-> {i['b']} [{i['kind']}]: {i['detail']}" for i in b.interfaces]
    o += ["", "## Requirements (with provenance)"]
    for r in b.requirements:
        why = r.get("rationale") or r.get("source") or ""
        mapped = f" -> `{r['metric']} {r['comparator']} {r['target']:g}`" if "metric" in r else " -> manual check"
        o.append(f"- {r['id']} [{r['provenance']}] {r['text']}{mapped}" + (f" ({why})" if why else ""))
    if b.cases:
        o += ["", "## Harness-owned cases (synthesized by code from the parameters above, not by the model)"]
        o += [f"- {c['kind']} `{c['id']}` [{c['provenance']}] {c['source']}: {c['basis']}" + (f" (for {c['subsystem']})" if c.get("subsystem") else "") for c in b.cases]
    cl = detail_checklist(b)
    if cl:
        gate = b.spec_fields.get("detail_min")
        o += ["", "## Detail / realism checklist (quality heuristic, not a correctness claim)",
              f"- hard gate: {'detail_score >= %g and >= %d distinct solids' % (gate, b.spec_fields.get('detail_min_parts', 0)) if gate is not None else 'off (advice only)'}"]
        o += [f"- {obj}: " + ", ".join(c["name"] for c in dd["must_include"]) for obj, dd in cl]
    if b.manual_checks:
        o += ["", "## Manual checks (not measurable by software)"] + [f"- {m['text']} ({m['reason']})" for m in b.manual_checks]
    if b.assumptions:
        o += ["", "## Assumptions made on your behalf"] + [f"- {a}" for a in b.assumptions]
    if b.open_questions:
        o += ["", "## Open questions (defaults will be used if unanswered)"] + [f"- {q['question']} (default: {q['default']}; {q['why']})" for q in b.open_questions]
    if b.answers:
        o += ["", "## Decisions"] + [f"- {a['question']} -> {a['answer']} [{a['source']}]" for a in b.answers]
    if b.constraints:
        o += ["", "## Constraints"] + [f"- {k}: {v}" for k, v in b.constraints.items()]
    if b.success_criteria:
        o += ["", "## Success criteria"] + [f"- {c}" for c in b.success_criteria]
    if b.risks or b.needs_physical_test:
        o += ["", "## Risks"] + [f"- {r}" for r in b.risks] + (["- Needs physical test: nothing here is proven by software alone."] if b.needs_physical_test else [])
    o += ["", "## Work plan"] + [f"{n}. {s}" for n, s in enumerate(b.work_plan, 1)]
    if b.warnings:
        o += ["", "## Harness notes (what post-processing changed)"] + [f"- {w}" for w in b.warnings]
    return "\n".join(o) + "\n"


def assumptions_section(b: Brief) -> str:
    items = list(b.assumptions) + [f"{a['question']} -> {a['answer']} (you answered)" for a in b.answers if a["source"] == "user"]
    inv = [f"[{r['provenance']}] {r['text']} ({r.get('rationale') or r.get('source')})" for r in b.requirements if r["provenance"] == "domain_default"]
    inv += [f"[{c['provenance']}] harness case {c['kind']} {c['id']}: {c['basis']}" for c in b.cases if c["provenance"] == "domain_default"]
    if not items and not inv:
        return ""
    return ("\n## Assumptions made on your behalf\n\nThese were not in your request. Change them and re-run if they are wrong.\n\n"
            + "\n".join(f"- {x}" for x in _dedupe(items + inv)) + "\n")
