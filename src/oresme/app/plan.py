"""Orchestration around the intent compiler: preflight (plan), decompose into subsystem projects, concept variants."""
from __future__ import annotations

import json
import re
from pathlib import Path

from oresme.harness.intent import (Brief, brief_to_objective, compile_intent, needs_plan, render_brief, resolve_questions,
                                   load_defaults)
from oresme.providers.base import Message, Provider, ProviderError

from . import project as P

MODES = ("ask", "auto", "off")


def default_mode(prompt: str) -> str:
    return "auto" if needs_plan(prompt) else "off"


def plan(prompt: str, provider: Provider, mode: str = "auto", ask=None, on_event=print, critique: bool = False,
         context: dict | None = None) -> Brief:
    try:
        brief = compile_intent(prompt, provider, context, critique)
    except (ProviderError, ValueError) as e:
        raise P.AppError(f"could not compile the request into a brief: {e}") from e
    on_event(f"brief: {len(brief.requirements)} requirement(s), {len(brief.subsystems)} subsystem(s), {len(brief.manual_checks)} manual check(s)")
    return resolve_questions(brief, mode, ask, on_event)


def write_brief(dest: Path, brief: Brief) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "BRIEF.md").write_text(render_brief(brief))
    return dest / "BRIEF.md"


def plan_only(prompt: str, provider: Provider, parent: Path, mode: str = "auto", ask=None, on_event=print) -> Path:
    brief = plan(prompt, provider, mode, ask, on_event)
    out = write_brief(parent / P.slugify(prompt, parent), brief)
    (out.parent / "brief.json").write_text(json.dumps(brief.to_dict(), indent=2))
    return out


def order(subsystems: list[dict]) -> list[dict]:
    """Dependency order (stable); cycles fall back to the listed order for the remainder."""
    done, out, rest = set(), [], list(subsystems)
    while rest:
        nxt = next((s for s in rest if all(d.lower() in done for d in s["depends_on"])), rest[0])
        rest.remove(nxt)
        done.add(nxt["name"].lower())
        out.append(nxt)
    return out


def integration_spec(brief: Brief) -> dict:
    """Interface fits/clearances as harness-owned requirements; unmeasurable interfaces become manual checks."""
    clr = load_defaults()["objects"]["enclosure"]["params"]["lid_clearance_mm"]["value"]
    reqs, manual = [], []
    for n, i in enumerate(brief.interfaces, 1):
        a, b = re.sub(r"\W+", "_", i["a"].lower()), re.sub(r"\W+", "_", i["b"].lower())
        if i["kind"] in ("fit", "mount"):
            reqs.append({"id": f"INT-{n}", "text": f"{i['a']} and {i['b']} do not overlap ({i['detail']})", "metric": "asm_interference_mm3",
                         "comparator": "<=", "target": 0.5, "unit": "mm3", "fixture": i["a"], "against": i["b"]})
        elif i["kind"] == "clearance":
            reqs.append({"id": f"INT-{n}", "text": f"clearance {i['a']}/{i['b']} ({i['detail']})", "metric": f"pair_gap_mm@{a}|{b}",
                         "comparator": ">=", "target": clr, "unit": "mm", "source": "defaults.json:enclosure.lid_clearance_mm"})
        else:
            manual.append({"text": f"{i['a']} <-> {i['b']} {i['kind']}: {i['detail']}", "reason": "interface kind has no software check"})
    return {"requirements": reqs, "manual_checks": manual,
            "note": "Child parts are assumed to share one coordinate frame (fixture pos 0,0,0). Check the assembled placement yourself."}


def should_decompose(brief: Brief) -> bool:
    """Auto-decompose: >= 2 subsystems AND (different disciplines OR a mount/clearance interface between them)."""
    if len(brief.subsystems) < 2:
        return False
    from oresme.harness.intent import load_defaults, matched_objects
    objs = load_defaults()["objects"]
    if any(objs[o].get("single_assembly") for o in matched_objects(brief.prompt or brief.goal)):
        return False   # a printable hand/arm/print-in-place gadget is ONE assembly: its parts must mate, clear and be checked together (use --decompose to force)
    if {s["discipline"] for s in brief.subsystems} == {"electronics"}:
        return False   # circ1: an all-electronics brief is ONE board/schematic; splitting it into N unsimulated sub-projects loses the system (use --decompose to force)
    return len({s["discipline"] for s in brief.subsystems}) >= 2 or any(i["kind"] in ("mount", "clearance") for i in brief.interfaces)


def _iface(brief: Brief, a: str, b: str) -> dict | None:
    """The declared interface between two subsystems; fit/mount win over clearance over electrical (placement-bearing first)."""
    rank = {"fit": 0, "mount": 1, "clearance": 2}
    hits = [i for i in brief.interfaces if {i["a"].lower(), i["b"].lower()} == {a.lower(), b.lower()}]
    return min(hits, key=lambda i: rank.get(i["kind"], 9)) if hits else None


# ---------------------------------------------------------------- vague-prompt guards: defaults, cap, estimate, checkpoint
LOW_QUALITY = 50              # prompt_quality score below which unanswered coach questions are filled with the coach's defaults
MAX_SUBSYSTEMS = 5            # default decomposition cap
CALLS_PER_SUBSYSTEM = 17      # camp6: 170 model calls / 10 subsystems
INPUT_TOKENS_PER_SUBSYSTEM = 450_000   # camp6: ~4.5M input tokens / 10 subsystems


def apply_coach_defaults(brief: Brief, prompt: str, ask=None, on_event=print, threshold: int = LOW_QUALITY) -> list[dict]:
    """Low-quality prompt and nobody to ask: take the coach's concrete default for each missing topic and RECORD it in the brief
    (assumption + answer with source 'default'; requirement keeps its domain_default/inferred provenance, never user_stated)."""
    if ask is not None:
        return []
    from oresme.harness.coach import TOPICS, plan_questions
    from oresme.harness.prompt_quality import prompt_quality
    q = prompt_quality(prompt)
    if q["score"] >= threshold:
        return []
    done = {a.get("question") for a in brief.answers}
    out = []
    for c in plan_questions(prompt):
        if c.question in done:
            continue
        label = TOPICS[c.topic][0] if c.topic in TOPICS else c.question.rstrip("?")
        brief.assumptions.append(f"{label}: {c.default} (coach default; prompt quality {q['score']}/100 and no one to ask)")
        brief.answers.append({"question": c.question, "answer": c.default, "source": "default"})
        req = {"id": f"B{len(brief.requirements) + 1}", "text": f"{label}: {c.default}", "provenance": c.default_provenance}
        if c.default_provenance == "domain_default":
            req["source"] = c.default_source or "coach default"
        else:
            req["rationale"] = "typical default chosen by the coach; you did not specify it"
        brief.requirements.append(req)
        out.append({"topic": c.topic, "answer": c.default})
    if out:
        on_event(f"prompt quality {q['score']}/100: applied {len(out)} coach default(s) as recorded assumptions (see BRIEF.md): " + ", ".join(o["topic"] for o in out))
    return out


def _merge(brief: Brief, names: list[str], into: dict) -> None:
    """Fold subsystems `names` into subsystem `into` (a dict that is in brief.subsystems or is added), repointing every reference."""
    low = {n.lower() for n in names}
    tgt = into["name"]
    brief.subsystems = [s for s in brief.subsystems if s["name"].lower() not in low or s is into]
    for s in brief.subsystems:
        s["depends_on"] = list(dict.fromkeys(tgt if d.lower() in low else d for d in s["depends_on"] if d.lower() != s["name"].lower() or s is not into))
        s["depends_on"] = [d for d in s["depends_on"] if d.lower() != s["name"].lower()]
    for coll in (brief.requirements, brief.cases):
        for r in coll:
            if r.get("subsystem", "").lower() in low:
                r["subsystem"] = tgt
    seen, ifs = set(), []
    for i in brief.interfaces:
        a, b = (tgt if i["a"].lower() in low else i["a"]), (tgt if i["b"].lower() in low else i["b"])
        if a.lower() == b.lower():
            continue
        key = (frozenset((a.lower(), b.lower())), i["kind"], i["detail"])
        if key not in seen:
            seen.add(key)
            ifs.append({**i, "a": a, "b": b})
    brief.interfaces = ifs


def cap_subsystems(brief: Brief, max_n: int = MAX_SUBSYSTEMS) -> list[str]:
    """Merge all electronics subsystems into one, then fold the tail (in dependency order) into the last kept subsystem until <= max_n.
    Returns warnings (also appended to brief.warnings) listing exactly what was merged."""
    notes: list[str] = []
    elec = [s for s in brief.subsystems if s["discipline"] == "electronics"]
    if len(elec) > 1:
        keep = elec[0]
        names = [s["name"] for s in elec[1:]]
        keep["role"] = "; ".join(dict.fromkeys(s["role"] for s in elec if s["role"]))
        keep["depends_on"] = list(dict.fromkeys(d for s in elec for d in s["depends_on"]))
        orig = keep["name"]
        keep["name"] = "Electronics"
        _merge(brief, [orig] + names, keep)
        notes.append(f"merged {len(elec)} electronics subsystems ({', '.join([orig] + names)}) into one 'Electronics' board/schematic")
    max_n = max(1, int(max_n))
    if len(brief.subsystems) > max_n:
        ordered = order(brief.subsystems)
        keepers, tail = ordered[:max_n], ordered[max_n:]
        into = keepers[-1]
        into["role"] = "; ".join(x for x in [into["role"]] + [f"{t['name']}: {t['role']}" for t in tail] if x)
        _merge(brief, [t["name"] for t in tail], into)
        notes.append(f"capped at {max_n} subsystems: merged {', '.join(t['name'] for t in tail)} into '{into['name']}'")
    brief.warnings.extend(notes)
    return notes


def estimate_cost(n_subsystems: int) -> dict:
    return {"subsystems": n_subsystems, "calls": n_subsystems * CALLS_PER_SUBSYSTEM,
            "input_tokens_m": round(n_subsystems * INPUT_TOKENS_PER_SUBSYSTEM / 1e6, 1)}


def _cp_path(group: Path) -> Path:
    return group / ".oresme" / "decompose.json"


def _load_cp(group: Path) -> dict:
    try:
        return json.loads(_cp_path(group).read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cp(group: Path, cp: dict) -> None:
    _cp_path(group).parent.mkdir(parents=True, exist_ok=True)
    _cp_path(group).write_text(json.dumps(cp, indent=2))


def find_resumable(parent: Path, goal: str) -> Path | None:
    """An earlier group for the same goal whose decomposition did not finish."""
    base = P.slugify(goal, Path("/nonexistent-oresme-root"))
    for g in sorted(parent.glob(base + "*")) if parent.is_dir() else []:
        cp = _load_cp(g)
        if cp.get("goal") == goal and not cp.get("complete"):
            return g
    return None


def decompose(brief: Brief, provider: Provider, parent: Path, on_event=print, create=None, max_subsystems: int = MAX_SUBSYSTEMS, **kw) -> list[Path]:
    """Create one project per subsystem in dependency order; a dependency's STEP becomes a harness-owned fixture of its dependents
    (placed from the declared interface frame where known), then integration checks and SYSTEM.md."""
    create = create or P.create
    if len(brief.subsystems) < 2:
        raise P.AppError("brief has fewer than 2 subsystems; nothing to decompose")
    group = find_resumable(parent, brief.goal)
    cp = _load_cp(group) if group else {}
    if group and isinstance(cp.get("brief"), dict):
        brief = Brief.from_dict(cp["brief"])     # resume with the exact (capped, defaulted) brief the first run used
    else:
        group = parent / P.slugify(brief.goal, parent)
        for w in cap_subsystems(brief, max_subsystems):
            on_event(f"warning: {w}")
        cp = {"goal": brief.goal, "built": {}, "complete": False, "brief": brief.to_dict()}
    built: dict[str, Path] = {}
    for k, name in cp["built"].items():
        if (parent / name).is_dir():
            built[k] = parent / name
    todo = [s for s in brief.subsystems if s["name"].lower() not in built]
    est = estimate_cost(len(todo))
    on_event(f"estimate: {len(todo)} subsystem(s) x ~{CALLS_PER_SUBSYSTEM} model calls = ~{est['calls']} calls, ~{est['input_tokens_m']}M input tokens"
             + (f" ({len(built)} already done, resuming from {group.name})" if built else "") + " (rough; camp6 measured these per-subsystem averages)")
    write_brief(group, brief)
    (group / "brief.json").write_text(json.dumps(brief.to_dict(), indent=2))
    spec = integration_spec(brief)
    (group / "INTEGRATION.json").write_text(json.dumps(spec, indent=2))
    _save_cp(group, cp)
    for s in order(brief.subsystems):
        if s["name"].lower() in built:
            on_event(f"== subsystem {s['name']}: already built ({built[s['name'].lower()].name}), skipping")
            continue
        reqs = [r["text"] for r in brief.requirements if r.get("subsystem", "").lower() == s["name"].lower() and not r.get("case")]
        mine = [c for c in brief.cases if c.get("subsystem", "").lower() == s["name"].lower() and c["kind"] != "spec_fields"]
        synth = mine + ([{"kind": "spec_fields", "id": "fields", "case": dict(brief.spec_fields), "reqs": []}] if mine and brief.spec_fields else [])
        mech_child = s["discipline"] != "electronics"
        ifs = [f"{i['kind']} with {i['b'] if i['a'] == s['name'] else i['a']}: {i['detail']}" for i in brief.interfaces if s["name"] in (i["a"], i["b"])]
        request = (f"{brief.goal}. Subsystem '{s['name']}': {s['role']}." + (" Requirements: " + "; ".join(reqs) + "." if reqs else "")
                   + (" Interfaces: " + "; ".join(ifs) + "." if ifs else "")
                   + (" Harness-owned checks already defined (do NOT define cases for these): " + "; ".join(r["text"] for c in mine for r in c["reqs"]) + "." if mine else ""))
        fixtures = [(d, built[d.lower()]) for d in s["depends_on"] if d.lower() in built]
        unusable = [d for d, p in fixtures if p.is_dir() and not ((p / "design.step").exists() or list(p.glob("*.kicad_pcb")))]
        if unusable:     # a dependency that produced no geometry/board must not abort this subsystem: build it unfitted and say so
            on_event(f"   (no geometry from {', '.join(unusable)}: building {s['name']} without it as a fixture; integration check stays manual)")
            brief.warnings.append(f"{s['name']} was built without fitting around {', '.join(unusable)} (that subsystem produced no STEP/PCB)")
            fixtures = [(d, p) for d, p in fixtures if d not in unusable]
        on_event(f"== subsystem {s['name']} ({s['discipline']})" + (f", fitting around {', '.join(d for d, _ in fixtures)}" if fixtures else ""))
        dis = {"print": "mechanical"}.get(s["discipline"], s["discipline"])
        try:
            o = create(request, provider, parent, dis if dis in P.DISCIPLINES else None, on_event=on_event, plan="off",
                       fit_projects=[p for _, p in fixtures], fit_interfaces=[_iface(brief, s["name"], d) for d, _ in fixtures],
                       **({"synth": synth} if mech_child and synth else {}), **kw)
        except ProviderError as e:
            raise P.AppError(f"{e}; progress saved ({len(built)} subsystem(s) done in {group}). Re-run the same command to resume.") from e
        built[s["name"].lower()] = o.project
        cp["built"][s["name"].lower()] = o.project.name
        _save_cp(group, cp)
    (group / "INTEGRATION.md").write_text(
        "# Integration\n\n" + "\n".join(f"- {r['id']}: {r['text']} -> `{r['metric']} {r['comparator']} {r['target']}`" for r in spec["requirements"])
        + "\n\n## Manual\n" + "\n".join(f"- {m['text']}" for m in spec["manual_checks"]) + f"\n\n{spec['note']}\n\nSubsystem projects: "
        + ", ".join(f"{k} -> {v.name}" for k, v in built.items()) + "\n")
    spec["results"] = run_integration(brief, built, spec)
    (group / "INTEGRATION.json").write_text(json.dumps(spec, indent=2))
    (group / "SYSTEM.md").write_text(system_report(brief, built, spec))
    cp["complete"] = True
    _save_cp(group, cp)
    on_event(f"wrote {group / 'SYSTEM.md'}")
    return list(built.values())


# ---------------------------------------------------------------- integration + system report
def measure_pair(a: Path, b: Path, pos_b=(0.0, 0.0, 0.0)) -> dict | None:
    """Overlap volume and gap between two STEP files (b translated by pos_b). None if the geometry kernel cannot do it."""
    try:
        from build123d import Pos, import_step
        A, B = import_step(str(a)), Pos(*pos_b) * import_step(str(b))
        v, gap = 0.0, float("inf")
        for x in A.solids():
            for y in B.solids():
                inter = x.intersect(y)
                ov = float(sum(z.volume for z in inter)) if inter else 0.0
                v += ov
                gap = min(gap, 0.0 if ov else float(x.distance_to(y)))
        return {"interference_mm3": round(v, 4), "gap_mm": None if gap == float("inf") else round(gap, 4)}
    except Exception:   # noqa: BLE001 - missing kernel / unreadable STEP: reported as not checked
        return None


def _state(project: Path) -> dict:
    try:
        return json.loads((project / ".oresme" / "state.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def run_integration(brief: Brief, built: dict[str, Path], spec: dict) -> list[dict]:
    """Interference/gap between each built child and the dependency fixtures it was placed against; everything else is listed as not checked."""
    out, clr = [], load_defaults()["objects"]["enclosure"]["params"]["lid_clearance_mm"]["value"]
    for s in brief.subsystems:
        child = built.get(s["name"].lower())
        if child is None:
            continue
        step = child / "design.step"
        deps = [d for d in s["depends_on"] if d.lower() in built]   # fixtures were added in this order, one per dependency
        for k, fx in enumerate(_state(child).get("fixtures", [])):
            dep = deps[k] if k < len(deps) else None
            who = f"{s['name']} vs {dep or fx['name']}"
            m = measure_pair(step, Path(fx["step"]), fx.get("pos", [0, 0, 0])) if step.exists() and Path(fx["step"]).exists() else None
            if m is None:
                out.append({"check": who, "status": "NOT CHECKED", "why": "geometry unavailable (no design.step, fixture, or CAD kernel)"})
                continue
            ok = m["interference_mm3"] <= 0.5
            out.append({"check": who, "status": "PASS" if ok else "FAIL", "metric": "interference_mm3", "value": m["interference_mm3"], "limit": "<= 0.5",
                        "gap_mm": m["gap_mm"], "placement": fx.get("placement", "shared origin"), "pos": fx.get("pos")})
            iface = _iface(brief, s["name"], dep) if dep else None
            if iface and iface["kind"] == "clearance" and m["gap_mm"] is not None:
                out.append({"check": f"clearance {who}", "status": "PASS" if m["gap_mm"] >= clr else "FAIL", "metric": "gap_mm", "value": m["gap_mm"], "limit": f">= {clr}"})
    return out


def _num(x: str) -> float | None:
    m = re.match(r"\s*([-+0-9.eE]+)", x or "")
    try:
        return float(m.group(1)) if m else None
    except ValueError:
        return None


def _ledger(project: Path) -> dict:
    rep = (project / "REPORT.md").read_text() if (project / "REPORT.md").exists() else ""
    rows = re.findall(r"^(PASS|FAIL|UNMEASURED|ASSUMED|UNTESTED)\b", rep, re.M)
    man = re.search(r"## Manual checks[^\n]*\n(.*?)(?=\n## |\Z)", rep, re.S)
    bom = project / "export" / "bom.csv"
    return {"gated": len(rows), "passed": rows.count("PASS"), "manual": [l[2:].strip() for l in (man.group(1).splitlines() if man else []) if l.startswith("- ")],
            "parts": max(0, len(bom.read_text().splitlines()) - 1) if bom.exists() else 1}


def system_report(brief: Brief, built: dict[str, Path], spec: dict) -> str:
    rows, mass, mass_n, parts, manual = [], 0.0, 0, 0, []
    for s in brief.subsystems:
        p = built.get(s["name"].lower())
        if p is None:
            rows.append(f"| {s['name']} | {s['discipline']} | not built | - | - | - |")
            continue
        m, led = measured(p), _ledger(p)
        g = _num(m["values"].get("mass (g)", ""))
        if g is not None:
            mass, mass_n = mass + g, mass_n + 1
        parts += led["parts"]
        manual += [(s["name"], t) for t in led["manual"]]
        rows.append(f"| {s['name']} | {s['discipline']} | {p.name} | {m['status']} | {led['passed']}/{led['gated']} gated passed | {'%.4g g' % g if g is not None else 'n/a'} |")
    res = spec.get("results", [])
    verified = [built.get(s["name"].lower()) is not None and measured(built[s["name"].lower()])["status"].startswith("VERIFIED") for s in brief.subsystems]
    bad = [r for r in res if r["status"] == "FAIL"]
    head = ("ALL SUBSYSTEMS VERIFIED against their stated requirements" if verified and all(verified) else f"{sum(verified)} of {len(verified)} subsystems verified")
    head += "; integration: " + (f"{len(bad)} FAILED" if bad else ("all measured checks passed" if res else "no integration check could be run"))
    o = [f"# System report: {brief.goal}", "", f"**{head}.** Software verification only; nothing here is a physical test.", "",
         "## Subsystems", "", "| subsystem | discipline | project | status | gated requirements | mass |", "|---|---|---|---|---|---|", *rows, "",
         "## Integration checks (assembled children, measured from the final STEP files)", ""]
    o += [f"- {r['status']} {r['check']}" + (f": {r['metric']} = {r['value']} (limit {r['limit']}); fixture placement: {r.get('placement')} at {r.get('pos')}" if "value" in r else f" ({r.get('why')})") for r in res] or ["- none could be run"]
    o += ["", "## Bill of materials roll-up", "", f"- parts: {parts} (electronics BOM rows + one per mechanical subsystem)",
          f"- mass: {mass:.4g} g summed over {mass_n} of {len(brief.subsystems)} subsystems that report a measured mass (electronics and purchased parts are not included)", "",
          "## Open manual checks (not measured by software)", ""]
    o += [f"- [{n}] {t}" for n, t in manual] + [f"- {m['text']}" for m in spec.get("manual_checks", [])] or ["- none"]
    o += ["", "## NOT verified", ""]
    nv = [f"- interface {i['a']} <-> {i['b']} [{i['kind']}]: {i['detail']}" for i in brief.interfaces if i["kind"] not in ("fit", "mount", "clearance")]
    unmeasured = [f"- {i['a']} <-> {i['b']} [{i['kind']}] has no assembled-geometry check (children are only compared where one is a harness fixture of the other)"
                  for i in brief.interfaces if i["kind"] in ("fit", "mount", "clearance") and not any(i["a"] in r["check"] and i["b"] in r["check"] for r in res)]
    o += nv + unmeasured + ["- electrical behaviour across subsystems, firmware, power budget and thermal coupling between children", "- anything that needs a physical prototype",
                            f"- fixture placement is a stated convention (see each integration line), not a designed mate: {spec.get('note', '')}"]
    return "\n".join(o) + "\n"


# ---------------------------------------------------------------- variants
CONCEPT_PROMPT = """Propose N materially different concept approaches (different topology or manufacturing process, not parameter tweaks)
for this brief. Reply with ONLY a JSON array: [{"name":"short","approach":"one sentence: topology + process"}]. No numbers, no results."""


def propose_concepts(brief: Brief, provider: Provider, n: int) -> list[dict]:
    reply = provider.complete([Message("system", CONCEPT_PROMPT.replace("N", str(n), 1)), Message("user", brief_to_objective(brief))]).text
    m = re.search(r"\[.*\]", reply, re.S)
    try:
        items = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        items = []
    out, seen = [], set()
    for it in items:
        if isinstance(it, dict) and it.get("approach") and re.sub(r"\W+", " ", it["approach"].lower()) not in seen:
            seen.add(re.sub(r"\W+", " ", it["approach"].lower()))
            out.append({"name": str(it.get("name") or f"concept {len(out) + 1}")[:40], "approach": str(it["approach"])[:240]})
    return out[:min(n, 3)]


_LINE = re.compile(r"^(PASS|FAIL|ASSUMED|UNTESTED|\w+)\s+(\S+):\s*(.*?)\s*->\s*([-+0-9.eE]+)", re.M)
_KEYS = (("mass", "mass (g)"), ("print time", "print time (min)"), ("safety factor", "safety factor"), ("cost", "cost"), ("filament", "filament (g)"))


def measured(project: Path) -> dict:
    """Pull gated numbers out of a project's REPORT.md (ledger lines only; nothing is computed here)."""
    rep = (project / "REPORT.md").read_text() if (project / "REPORT.md").exists() else ""
    status = (re.search(r"\*\*Status: (.*?)\*\*", rep) or [None, "?"])[1]
    vals = {}
    for st, rid, text, val in _LINE.findall(rep):
        for k, col in _KEYS:
            if k in text.lower():
                vals.setdefault(col, f"{float(val):.4g}" + ("" if st == "PASS" else f" ({st})"))
    return {"status": status, "values": vals}


def compare_table(rows: list[dict]) -> str:
    cols = [c for _, c in _KEYS if any(c in r["values"] for r in rows)]
    t = ["| concept | approach | status | " + " | ".join(cols) + " |", "|" + "---|" * (3 + len(cols))]
    for r in rows:
        t.append(f"| {r['name']} | {r['approach']} | {r['status']} | " + " | ".join(r["values"].get(c, "n/a") for c in cols) + " |")
    rec = recommendation(rows, cols)
    return "\n".join(t) + f"\n\nRecommendation: {rec}\n"


def recommendation(rows: list[dict], cols: list[str]) -> str:
    ok = [r for r in rows if r["status"].startswith("VERIFIED")]
    for col in ("mass (g)", "print time (min)", "cost"):
        if col in cols and len(ok) >= 2 and all(col in r["values"] and "(" not in r["values"][col] for r in ok):
            best = min(ok, key=lambda r: float(r["values"][col]))
            return f"{best['name']} has the lowest measured {col} among verified concepts; this ignores everything not measured."
    return "none. There are not enough measured numbers shared by two or more verified concepts to prefer one."


def variants(brief: Brief, provider: Provider, parent: Path, n: int = 3, on_event=print, create=None, **kw) -> Path:
    create = create or P.create
    concepts = propose_concepts(brief, provider, n)
    if not concepts:
        raise P.AppError("the model proposed no usable concepts")
    group = parent / (P.slugify(brief.goal, parent) + "-variants")
    write_brief(group, brief)
    rows = []
    dis = next((d for d in brief.disciplines if d in P.DISCIPLINES), None)
    for c in concepts:
        on_event(f"== concept {c['name']}: {c['approach']}")
        o = create(brief_to_objective(brief) + f"\nConcept approach: {c['approach']}", provider, parent, dis, on_event=on_event, plan="off", **kw)
        rows.append({**c, "project": o.project.name, **measured(o.project)})
    (group / "VARIANTS.md").write_text("# Concept comparison\n\nNumbers come from each project's verified REPORT.md; n/a means not measured.\n\n" + compare_table(rows))
    return group
