"""Deterministic CASE SYNTHESIS: turn stated / domain-default parameters into harness-owned verification cases.

The LLM never writes these. For every object recognised in the prompt, defaults.json carries `cases` templates (LoadCase, ModalCase,
ThermalCase, PoseCase, ActuatorCase, MachineCase, MotionCase, fits, spec fields) whose numbers come from the object's params
(user-stated in the prompt when a number is found next to the right keyword, else a bounded, sourced domain_default). Each synthesized
entry is validated through spec_from_dict (the same machinery the real spec uses); measurable requirements become gated, anything the
machinery rejects is reported and stays a manual check."""
from __future__ import annotations

import ast
import math
import operator
import re

from . import spec as S

_SPEC_KEYS = ("load_cases", "modal_cases", "thermal_cases", "actuator_cases", "pose_cases", "machine_cases", "motion_cases", "frame_cases", "fits", "stacks", "probes")
_PER_CASE = (S.PER_ACTUATOR | S.PER_MACHINE | S.PER_BUCKLING | S.PER_LOAD_CASE | S.PER_MODAL | S.PER_POSE | S.PER_THERMAL | S.PER_MOTION | S.PER_FRAME)
_UNITS = {
    "mm": {"mm": 1, "cm": 10, "m": 1000, "in": 25.4, "inch": 25.4, "inches": 25.4}, "kg": {"kg": 1, "g": 0.001, "lb": 0.4536, "lbs": 0.4536},
    "g": {"g": 1, "kg": 1000}, "V": {"v": 1, "volt": 1, "volts": 1}, "W": {"w": 1, "watt": 1, "watts": 1}, "N": {"n": 1, "kn": 1000},
    "Hz": {"hz": 1, "khz": 1000}, "C": {"c": 1, "°c": 1}, "deg": {"deg": 1, "degrees": 1, "°": 1}, "rpm": {"rpm": 1}, "N.m": {"nm": 1, "n.m": 1},
    "h": {"h": 1, "hours": 1, "hrs": 1}, "mA": {"ma": 1, "a": 1000}, "A": {"a": 1, "ma": 0.001}, "s": {"s": 1, "sec": 1}, "mAh": {"mah": 1, "ah": 1000},
}
_NUM = r"(\d+(?:\.\d+)?)"
_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}


def _eval(expr: str, env: dict) -> float:
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _BINOPS:
            return _BINOPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        raise ValueError(f"unsupported expression {expr!r}")
    return float(ev(ast.parse(expr, mode="eval")))


def _subst(x, env: dict):
    """'$name' -> param value, '=expr' -> evaluated number; recurse into dicts and lists."""
    if isinstance(x, str):
        if x.startswith("$"):
            return env[x[1:]]
        if x.startswith("="):
            return round(_eval(x[1:], env), 6)
        return x
    if isinstance(x, dict):
        return {k: _subst(v, env) for k, v in x.items()}
    if isinstance(x, list):
        return [_subst(v, env) for v in x]
    return x


class _Fmt(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def _text(t: str, env: dict) -> str:
    try:
        return t.format_map(_Fmt(env))
    except (ValueError, KeyError, IndexError):
        return t


def _user_value(low: str, pr: dict) -> float | None:
    """A number the prompt states for this param: `re` (group 1 number, optional group 2 unit) or a number+unit near one of `kw`."""
    table = _UNITS.get(pr.get("unit", ""), {})
    if pr.get("re"):
        m = re.search(pr["re"], low)
        if not m:
            return None
        u = (m.group(2) if m.lastindex and m.lastindex >= 2 else "") or ""
        return float(m.group(1)) * table.get(u.lower(), 1)
    if pr.get("kw") and table:
        units = "|".join(sorted((re.escape(u) for u in table), key=len, reverse=True))
        for m in re.finditer(rf"{_NUM}\s*({units})(?![a-z])", low):
            before, after = low[max(0, m.start() - 30):m.end()], low[m.end():m.end() + 18]
            if any(re.search(rf"\b{re.escape(k)}", before) or re.search(rf"\b{re.escape(k)}", after) for k in pr["kw"]):
                return float(m.group(1)) * table[m.group(2)]
    return None


def resolve_params(params: dict, prompt: str, warn: list[str], label: str) -> dict[str, dict]:
    low = prompt.lower()
    out = {}
    for name, pr in params.items():
        u = _user_value(low, pr)
        if u is not None and not pr["min"] <= u <= pr["max"]:
            warn.append(f"{label}.{name}: stated {u:g} is outside the sanity bounds [{pr['min']}, {pr['max']}] -> default {pr['value']} used")
            u = None
        out[name] = {"value": float(u if u is not None else pr["value"]), "prov": "user_stated" if u is not None else "domain_default", "unit": pr.get("unit", ""), "source": pr.get("source", "")}
    return out


def _case_metric(base: str, cid: str) -> str:
    return f"{base}@{cid}" if base in _PER_CASE else base


def _build(tpl: dict, vals: dict[str, dict], origin: str, objkey: str, obj_src: str) -> dict:
    env = {k: v["value"] for k, v in vals.items()}
    env.update({"pi": math.pi, "g": 9.81})
    cid = tpl["id"]
    case = _subst(tpl["case"], env)
    used = {k for k in vals if k in str(tpl)}   # params the template references (by name)
    user = any(vals[k]["prov"] == "user_stated" for k in used)
    reqs = []
    for base, cmp, target, text in tpl["reqs"]:
        reqs.append({"text": _text(text, env), "metric": _case_metric(base, cid), "comparator": cmp, "target": float(_subst(target, env)),
                     "unit": S.METRICS.get(base, "")})
    srcs = "; ".join(f"{k}={vals[k]['value']:g}{vals[k]['unit']} ({'stated in prompt' if vals[k]['prov'] == 'user_stated' else vals[k]['source']})" for k in sorted(used))
    return {"kind": tpl["kind"], "id": cid, "case": case, "reqs": reqs, "object": objkey, "where": tpl.get("where", []),
            "provenance": "user_stated" if user else "domain_default", "source": f"defaults.json:{origin}.cases.{cid}",
            "basis": srcs or obj_src, "params": {k: vals[k]["value"] for k in sorted(used)}}


def _gate(tpl: dict, low: str) -> str | None:
    """None if the template applies, else the reason it was skipped."""
    wa = tpl.get("when_any")
    if wa and not any(w in low for w in wa):
        return tpl.get("needs") or f"needs one of {wa}"
    return None


def _force_n(low: str) -> float | None:
    m = re.search(rf"{_NUM}\s*(kn|n|kg)\b", low)
    return float(m.group(1)) * {"kn": 1000, "n": 1, "kg": 9.81}[m.group(2)] if m else None


def _prompt_machine(low: str, defaults: dict, warn: list[str]) -> list[dict]:
    """Machine cases only when the prompt states the loads (the tool needs them; nothing is invented)."""
    md, out = defaults.get("machine_defaults", {}), []
    F = _force_n(low)
    ent = lambda kind, cid, loads, reqs, basis: {"kind": "machine_cases", "id": cid, "case": {"id": cid, "kind": kind, "loads": loads}, "reqs": reqs, "object": "prompt",  # noqa: E731
                                                  "where": [], "provenance": "user_stated", "source": f"defaults.json:machine_defaults.{kind}", "basis": basis, "params": {}}
    m = re.search(r"\b(m\d{1,2})\b", low)
    if m and F and re.search(r"\b(bolt|screw|fastener)", low):
        grade = (re.search(r"\b(4\.8|5\.8|8\.8|10\.9|12\.9)\b", low) or [None, md.get("bolt_grade", "8.8")])[1]
        sf = md["bolt_sf"]["value"]
        out.append(ent("bolt", "p_bolt", {"size": m.group(1).upper(), "grade": grade, "P_max_N": round(F, 3)},
                       [{"text": f"bolt does not separate under {F:g} N (safety >= {sf:g})", "metric": "bolt_sf_separation@p_bolt", "comparator": ">=", "target": sf, "unit": ""},
                        {"text": f"bolt does not yield under {F:g} N (safety >= {sf:g})", "metric": "bolt_sf_yield@p_bolt", "comparator": ">=", "target": sf, "unit": ""}],
                       f"size/load stated; grade {grade}; safety {sf:g} from defaults.json:machine_defaults.bolt_sf"))
    if re.search(r"\bspring\b", low) and F:
        tr = re.search(rf"{_NUM}\s*mm\s*(?:of\s*)?(?:travel|stroke|deflection|compression)", low)
        sf = md["spring_sf"]["value"]
        loads = {"F_max_N": round(F, 3), **({"travel_mm": float(tr.group(1))} if tr else {})}
        out.append(ent("spring", "p_spring", loads,
                       [{"text": f"spring shear safety factor >= {sf:g} at {F:g} N", "metric": "safety_factor_spring@p_spring", "comparator": ">=", "target": sf, "unit": ""},
                        {"text": "spring does not coil-bind at 15% overrun", "metric": "spring_solid_ok@p_spring", "comparator": "==", "target": 1.0, "unit": ""},
                        {"text": "spring does not buckle", "metric": "spring_buckling_ok@p_spring", "comparator": "==", "target": 1.0, "unit": ""}],
                       f"force{'/travel' if tr else ''} stated; safety {sf:g} from defaults.json:machine_defaults.spring_sf"))
    rpm = re.search(rf"{_NUM}\s*rpm", low)
    if re.search(r"\bbearing", low) and rpm and F:
        life = re.search(rf"{_NUM}\s*(?:h|hours|hrs)\b", low)
        lh = float(life.group(1)) if life else md["bearing_life_h"]["value"]
        out.append(ent("bearing", "p_bearing", {"rpm": float(rpm.group(1)), "Fr_N": round(F, 3)},
                       [{"text": f"bearing L10 life >= {lh:g} h at {rpm.group(1)} rpm", "metric": "bearing_l10_h@p_bearing", "comparator": ">=", "target": lh, "unit": "h"}],
                       "rpm/load stated; life " + ("stated" if life else "from defaults.json:machine_defaults.bearing_life_h")))
        if not life:
            out[-1]["provenance"] = "domain_default"
    return out


def _prompt_fits(low: str) -> list[dict]:
    out = []
    for n, m in enumerate(re.finditer(r"\b(h\d{1,2})/([a-z]{1,2}\d{1,2})\b", low), 1):
        code = m.group(1).upper() + "/" + m.group(2).lower()
        nom = re.search(rf"{_NUM}\s*mm", low[max(0, m.start() - 40):m.end() + 40])
        if not nom:
            continue
        cid = f"p_fit{n}"
        reqs = [{"text": f"{code} fit on {nom.group(1)} mm has clearance (not interference)", "metric": "fit_min_clearance_mm", "comparator": ">=", "target": 0.0, "unit": "mm"}] \
            if code.split("/")[1][0] in "defgh" else []
        out.append({"kind": "fits", "id": cid, "case": {"id": cid, "nominal": float(nom.group(1)), "fit": code}, "reqs": reqs, "object": "prompt", "where": [],
                    "provenance": "user_stated", "source": "prompt fit code", "basis": f"fit {code} and nominal {nom.group(1)} mm stated", "params": {}})
    return out


def _process(low: str, defaults: dict) -> dict:
    proc = next((p for p, ws in defaults.get("process_words", {}).items() if any(w in low for w in ws)), "")
    if not proc:
        return {}
    out = {"process": proc}
    if proc == "sheet_metal":
        m = re.search(rf"{_NUM}\s*mm\s*(?:thick\s*)?(?:steel|aluminium|aluminum|sheet|stainless)", low)
        if m:
            out["sheet_thickness_mm"] = float(m.group(1))
    if proc == "injection_mold":
        m = re.search(rf"{_NUM}\s*(?:deg|degrees?|°)\s*(?:of\s*)?draft", low)
        if m:
            out["draft_deg"] = float(m.group(1))
    m = re.search(rf"{_NUM}\s*mm\s*(?:end\s*mill|cutter|tool)", low)
    if proc == "cnc" and m:
        out["cutter_dia_mm"] = float(m.group(1))
    return out


def _detail_fields(prompt: str, objects: list[str], defaults: dict, warn: list[str]) -> dict:
    """Detail / realism layer: the matched object classes' checklist always applies as ADVICE (detail_objects); the hard `detail_min` gate is switched on
    only for vague / showpiece / consumer-product prompts, never when the user asked for something simple. Deterministic; a quality heuristic."""
    from oresme.tools import detail as D
    thr = D.thresholds(defaults, objects)
    if not thr:
        return {}
    on, why = D.wants_detail(prompt, objects, defaults)
    if not on and any(defaults["objects"][o].get("single_assembly") for o in objects):
        on, why = True, "printable hand/arm/print-in-place class: a one-blob 'verified' design is not acceptable even for a specific prompt"
    out: dict = {"detail_objects": thr["objects"]}
    if any(defaults["objects"][o].get("joints_check") for o in objects):
        out["joints_gate"] = 1.0
    if on:
        out.update(detail_min=thr["min_score"], detail_min_parts=thr["min_parts"])
        warn.append(f"detail gate enabled for {thr['primary']}: detail_score >= {thr['min_score']:g}, >= {thr['min_parts']} distinct solids ({why}); "
                    "a quality heuristic, not a correctness claim - say 'simple' to switch it off")
    else:
        warn.append(f"detail advice only for {thr['objects']} (no hard gate: {why})")
    return out


def synthesize(prompt: str, objects: list[str], defaults: dict, warn: list[str], disciplines: list[str] | None = None, extra_text: str = "") -> dict:
    """-> {"entries": [...], "spec_fields": {...}, "skipped": [(what, why)]}. Pure and deterministic."""
    low = prompt.lower()
    entries, skipped, fields = [], [], {}
    specific = [o for o in objects if not defaults["objects"][o].get("generic") and defaults["objects"][o].get("cases")]
    for o in objects:
        od = defaults["objects"][o]
        if od.get("generic") and specific:
            continue
        if not od.get("cases"):
            continue
        vals = resolve_params(od["params"], prompt, warn, o)
        for tpl in od["cases"]:
            why = _gate(tpl, low)
            if why:
                skipped.append((f"{o}.{tpl['id']}", why))
                continue
            try:
                entries.append(_build(tpl, vals, o, o, od["params"].get(next(iter(od["params"])), {}).get("source", "")))
            except (KeyError, ValueError, ZeroDivisionError) as e:
                skipped.append((f"{o}.{tpl['id']}", f"template error {e}"))
    for trig in defaults.get("triggers", []):
        if trig.get("words") and not any(w in low for w in trig["words"]):
            continue
        if trig["name"] == "load" and any(e["kind"] == "load_cases" for e in entries):
            continue   # an object-specific load case already covers the stated load
        vals = resolve_params(trig["params"], prompt, warn, "triggers." + trig["name"])
        req = [k for k, v in trig["params"].items() if v.get("required")]
        if any(vals[k]["prov"] != "user_stated" for k in req):
            continue
        if trig["name"] == "thermal" and vals["power_w"]["prov"] != "user_stated" and not re.search(r"\bdissipat|heat ?sink|overheat", low):
            skipped.append(("triggers.thermal", "no dissipated power stated; the default 5 W would be invented for a part with no heat source"))
            continue
        for tpl in trig["cases"]:
            entries.append(_build(tpl, vals, "triggers." + trig["name"], "trigger:" + trig["name"], ""))
    entries += _prompt_machine(low, defaults, warn) + _prompt_fits(low)
    if not disciplines or any(d in ("mechanical", "print", "mechatronic") for d in disciplines):
        from oresme.tools.probes import derive    # requirement text -> deterministic geometry probes (hole/wall/bbox/clearance/symmetry/mount pattern)
        seen_p = set()
        for e in derive(prompt + "\n" + extra_text):
            k = (e["case"]["kind"], str({a: b for a, b in e["case"].items() if a != "id"}))
            if k not in seen_p:
                seen_p.add(k)
                e["id"] = e["case"]["id"] = f"pr_{len(seen_p)}"
                e["reqs"][0]["metric"] = f"probe_ok@{e['id']}"
                entries.append(e)
    fields.update(_process(low, defaults))
    for o in objects:   # an object class may fix the manufacturing process (sheet-metal bracket, CNC housing); words in the prompt win
        if defaults["objects"][o].get("process") and "process" not in fields and (not defaults["objects"][o].get("generic") or not specific):
            fields["process"] = defaults["objects"][o]["process"]
    fields.update(_detail_fields(prompt, objects, defaults, warn))
    for e in list(entries):   # spec-field templates (service temperature) are not cases
        if e["kind"] == "spec_fields":
            for k, v in e["case"].items():
                fields.setdefault(k, float(v))   # a value read from the prompt (_process) is never overridden by a default
    return {"entries": entries, "spec_fields": fields, "skipped": skipped}


def _spec_dict(entries: list[dict], fields: dict) -> dict:
    d: dict = {"objective": "synth", "material": "PLA", "requirements": [], **{k: [] for k in _SPEC_KEYS}}
    for e in entries:
        if e["kind"] in _SPEC_KEYS:
            d[e["kind"]].append(e["case"])
    d.update({k: v for k, v in fields.items() if k in ("process", "sheet_thickness_mm", "draft_deg", "cutter_dia_mm", "service_temp_c")})
    return d


def validate_entries(entries: list[dict], fields: dict) -> tuple[list[dict], list[dict], list[str]]:
    """Run each entry through spec_from_dict (same constructors the real spec uses). -> (ok entries, manual checks, warnings)."""
    ok, manual, warn = [], [], []
    for e in entries:
        if e["kind"] == "spec_fields":
            ok.append(e)
            continue
        try:
            if e["kind"] == "machine_cases" and e["case"].get("kind") not in S._MACHINE_KINDS:
                raise ValueError(f"unknown machine kind {e['case'].get('kind')!r}")
            if e["kind"] == "actuator_cases" and not e["case"].get("load", {}).get("drive"):
                raise ValueError("actuator case without a drive")
            S.spec_from_dict(_spec_dict([e], {}))
        except Exception as ex:   # noqa: BLE001 - any malformed template value
            warn.append(f"case {e['id']} dropped ({type(ex).__name__}: {ex})")
            manual += [{"text": r["text"], "reason": f"the harness case {e['id']} could not be built ({ex})"} for r in e["reqs"]]
            continue
        ok.append(e)
    # cross-check: every requirement's case must exist in the validated set
    spec = S.spec_from_dict(_spec_dict([e for e in ok if e["kind"] in _SPEC_KEYS], {}))
    ids = {"modal": {c.id for c in spec.modal_cases}, "thermal": {c.id for c in spec.thermal_cases}, "buckling": set(), "actuator": {c.id for c in spec.actuator_cases},
           "machine": {c.id for c in spec.machine_cases}, "pose": {c.id for c in spec.pose_cases}, "motion": {c.id for c in spec.motion_cases}, "frame": {c.id for c in spec.frame_cases},
           "probe": {c["id"] for c in spec.probes}}
    lc_ids = {c.id for c in spec.load_cases}
    for e in ok:
        keep = []
        for r in e["reqs"]:
            base, _, lc = r["metric"].partition("@")
            bad = None
            if base not in S.METRICS:
                bad = f"{base} is not a harness metric"
            elif S.case_ids_ok(base, lc, lc_ids, ids) is False or (base in S.PER_LOAD_CASE and lc not in lc_ids):
                bad = f"the case {lc!r} for {base} was not built"
            if bad:
                manual.append({"text": r["text"], "reason": bad})
            else:
                keep.append(r)
        e["reqs"] = keep
    return ok, manual, warn


def apply_to_spec(spec, entries: list[dict], fields: dict | None = None) -> int:
    """Add harness-owned cases + their requirements to a ProjectSpec (mechanical). Existing ids are never overwritten. -> requirements added."""
    from .requirements import Requirement
    add = {"load_cases": (spec.load_cases, lambda c: S.LoadCase(c["id"], c.get("fixed", []), c.get("loads", []), c.get("description", ""), c.get("part"))),
           "modal_cases": (spec.modal_cases, S.modal_case_from_dict), "thermal_cases": (spec.thermal_cases, S.thermal_case_from_dict),
           "actuator_cases": (spec.actuator_cases, S.actuator_case_from_dict), "pose_cases": (spec.pose_cases, S.pose_case_from_dict),
           "machine_cases": (spec.machine_cases, S.machine_case_from_dict), "motion_cases": (spec.motion_cases, S.motion_case_from_dict),
           "frame_cases": (spec.frame_cases, S.frame_case_from_dict),
           "fits": (spec.fits, lambda c: c), "stacks": (spec.stacks, lambda c: c), "probes": (spec.probes, lambda c: dict(c))}
    n = 0
    have = {r.id for r in spec.requirements}
    fields = dict(fields or {})
    for e in entries:
        if e["kind"] == "spec_fields":
            fields.update(e["case"])
        if e["kind"] in add:
            lst, mk = add[e["kind"]]
            if any((x.get("id") if isinstance(x, dict) else x.id) == e["id"] for x in lst):
                continue
            lst.append(mk(e["case"]))
        elif e["kind"] != "spec_fields":
            continue
        for k, r in enumerate(e["reqs"], 1):
            rid = f"S-{e['id']}-{k}"
            if rid in have:
                continue
            spec.requirements.append(Requirement(rid, r["text"], r["metric"], r["comparator"], float(r["target"]), r.get("unit", ""), 0.0))
            have.add(rid)
            n += 1
    for k, v in fields.items():
        if k in ("process", "sheet_thickness_mm", "draft_deg", "cutter_dia_mm", "service_temp_c") and not getattr(spec, k, None):
            setattr(spec, k, v)
    if fields.get("joints_gate") and hasattr(spec, "joints_gate"):
        spec.joints_gate = True
    if hasattr(spec, "detail_objects") and fields.get("detail_objects") and not spec.detail_objects:
        spec.detail_objects = list(fields["detail_objects"])
        if fields.get("detail_min") is not None and spec.detail_min is None:
            spec.detail_min, spec.detail_min_parts = float(fields["detail_min"]), int(fields.get("detail_min_parts", 0))
            # a product-like multi-part design contradicts a generated "solid_count == 1" requirement: drop it and say so (honest, not silent)
            drop = [r for r in spec.requirements if r.metric == "solid_count" and r.comparator == "==" and r.target == 1]
            for r in drop:
                spec.requirements.remove(r)
            if drop:
                spec.manual_checks.append({"text": "single-solid requirement dropped", "reason": "the detail gate asks for a multi-part product; solid_count == 1 contradicts it (assembly validity is still checked by is_valid)"})
    return n
