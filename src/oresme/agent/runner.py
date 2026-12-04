from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Message, Provider, ProviderError

from .report import write_delivery
from .state import DesignState
from . import etools
from .tools import DOC, Toolbox

SYSTEM_HEAD = {
    "mechanical": "You are Oresme's mechanical design agent. Design the part or multi-part assembly requested by calling tools; a deterministic",
    "electronics": "You are Oresme's electronics design agent. You design ONE circuit by calling tools; a deterministic",
}
SYSTEM = """{head}
harness measures everything. Rules:
- Never state a measurement yourself; get it from a tool. The harness verifies requirements independently.
- Use only the engineering tool JSON protocol below; never run provider CLI shell, filesystem or network tools.
- Prefer deterministic tools over guessing: use `tune` to hit mass/size targets, `calc` to size sections before FEA.
- Requirements, material and load cases are fixed by the harness and cannot be changed or reinterpreted.
- Work economically; verify with the tools, then finish.
- After set_design or set_circuit, use verify {{}} to run the existing spec-owned checks in one call. It does not deliver; finish remains required.
- If finish reports unmet requirements, revise the design and re-verify.

"""

def printing_rules(material: str) -> str:
    """Key design-for-printing rules (knowledge/printing.md) for printable polymers; empty for metals or if the file is absent."""
    from oresme.harness.rules import process_for
    f = __import__("oresme").knowledge_dir() / "printing.md"
    if process_for(material) is None or not f.exists():
        return ""
    m = re.search(r"<!-- agent-rules -->(.*?)<!-- /agent-rules -->", f.read_text(), re.S)
    return "\n" + m.group(1).strip() + "\n\n" if m else ""


def detail_rules_text(spec) -> str:
    """Detail/realism guidance (knowledge/detail.md) for mechanical specs, plus the object-class checklist when the spec names classes. Heuristic, never a gate by itself."""
    f = __import__("oresme").knowledge_dir() / "detail.md"
    if getattr(spec, "discipline", "mechanical") != "mechanical" or not f.exists():
        return ""
    m = re.search(r"<!-- agent-rules -->(.*?)<!-- /agent-rules -->", f.read_text(), re.S)
    out = "\n" + m.group(1).strip() + "\n" if m else ""
    objs = list(getattr(spec, "detail_objects", []) or [])
    if objs:
        from oresme.harness.intent import load_defaults
        from oresme.tools.detail import detail_spec
        d = load_defaults()
        for o in objs:
            ds = detail_spec(d, o)
            if ds:
                out += f"Expected components for {o} (>= {ds.get('min_parts', 0)} distinct solids): " + "; ".join(c["name"] for c in ds["must_include"]) + "\n"
        if getattr(spec, "detail_min", None) is not None:
            out += f"DETAIL GATE ON: detail_score >= {spec.detail_min:g}, >= {spec.detail_min_parts} distinct solids, >= 60% of the components above (heuristic gate set by the harness).\n"
    return out + "\n" if out else ""


def machine_rules(spec) -> str:
    """Machine-element notes (knowledge/machine_elements.md) when the spec has machine cases; empty otherwise or if the file is absent."""
    f = __import__("oresme").knowledge_dir() / "machine_elements.md"
    if not getattr(spec, "machine_cases", None) or not f.exists():
        return ""
    m = re.search(r"<!-- agent-rules -->(.*?)<!-- /agent-rules -->", f.read_text(), re.S)
    return "\n" + m.group(1).strip() + "\n\n" if m else ""


def manufacturing_rules(spec) -> str:
    """Key DFM rules (knowledge/manufacturing.md) for the spec's non-print process (cnc, sheet metal, mold, cast); empty otherwise."""
    from oresme.harness.rules import mfg_process
    f = __import__("oresme").knowledge_dir() / "manufacturing.md"
    proc = mfg_process(spec) if getattr(spec, "discipline", "mechanical") == "mechanical" else None
    if not proc or not f.exists():
        return ""
    m = re.search(rf"<!-- agent-rules:{proc} -->(.*?)<!-- /agent-rules:{proc} -->", f.read_text(), re.S)
    return "\n" + m.group(1).strip() + "\n\n" if m else ""


_BLOCK = re.compile(r"```(?:tool|json)?\s*\n(\{.*?\})\s*\n```", re.S)


def parse_call(text: str) -> tuple[str, dict] | None:
    def normalize(d):
        if not isinstance(d, dict):
            return None
        if isinstance(d.get("output_schema"), dict):
            d = d["output_schema"]
        if not isinstance(d.get("tool"), str) or not d["tool"]:
            return None
        if "arguments_json" in d:
            raw = d["arguments_json"]
            if not isinstance(raw, str):
                return None
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                return None
            return (d["tool"], args) if isinstance(args, dict) else None
        args = d.get("args") or {}
        return (d["tool"], args) if isinstance(args, dict) else None

    for m in _BLOCK.finditer(text):
        try:
            d = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        parsed = normalize(d)
        if parsed is not None:
            return parsed
    m = re.search(r'\{\s*"tool"\s*:.*\}', text, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            parsed = normalize(d)
            if parsed is not None:
                return parsed
        except json.JSONDecodeError:
            pass
    # Some constrained-output providers wrap the declared object in a top-level field.
    m = re.search(r'\{\s*"output_schema"\s*:.*\}', text, re.S)
    if m:
        try:
            parsed = normalize(json.loads(m.group(0)))
            if parsed is not None:
                return parsed
        except json.JSONDecodeError:
            pass
    return None


@dataclass
class AgentResult:
    delivered: bool
    steps: int
    state: DesignState
    report_path: Path | None


def describe(spec: ProjectSpec) -> str:
    reqs = "\n".join(f"- {r.id}: {r.text} [{r.metric} {r.comparator} {r.target}{r.unit}, tol {r.tolerance}]"
                     for r in spec.requirements)
    lcs = "\n".join(f"- {c.id}: {c.description}\n    selected solid: {c.part or 'whole model'}\n    fixed: {c.fixed}\n    loads: {c.loads}" for c in spec.load_cases) or "(none)"
    fx = ""
    if spec.sim:
        fp = ", ".join(f"{p['ref']}={p['lib'].split(':')[1]}({p.get('value','')})" for p in spec.sim["fixture"]["parts"])
        fx = (f"\nFixed test fixture (added to your circuit automatically; do not add sources/supplies, do not use these refs): {fp}"
              f"\nFixture nets: {list(spec.sim['fixture']['nets'])}  Analysis: {spec.sim['analysis']}  Probes: {spec.sim['probes']}")
    for f in spec.fixtures:
        fx += (f"\nHarness-owned fixture part '{f['name']}' (STEP, at {f.get('pos', [0, 0, 0])}) is available in your script as "
               f"FIXTURES['{f['name']}'] (a build123d Shape, read-only context: you may use its bounding box or subtract it, but it is not part of your result). "
               f"Fit is measured as pair_gap_mm@design|{f['name']} and pair_interference_mm3@design|{f['name']} (or your own part labels).")
    if getattr(spec, "materials", None):
        fx += f"\nPer-part materials fixed by the spec (label your solids with .label): {spec.materials}; all other solids use {spec.material}."
    if getattr(spec, "agent_chooses_material", None):
        fx += f"\nYou may choose materials with set_materials for: {spec.agent_chooses_material} (compare_materials gives measured trade-offs)."
    if getattr(spec, "service_temp_c", None) is not None:
        fx += f"\nService temperature {spec.service_temp_c:g} C: every material's max service temperature must cover it (gated)."
    for c in getattr(spec, "frame_cases", None) or []:
        fx += (f"\nFrame case {c.id} (fixed by the spec; set_frame then frame_check {c.id}): supports {c.supports}; loads {c.loads}; self weight {c.self_weight}; "
               f"buckling effective-length factor {c.k_buckling:g}. Regions are over your frame's nodes; you choose geometry, profiles and joints only.")
    if getattr(spec, "discipline", "") == "electronics":
        try:     # circ1: object-class checklist (tools/circ_checklist.py) shown up front so the agent designs to it
            from oresme.tools.circ_checklist import brief_text
            fx += ("\n" + brief_text(spec.objective)) if brief_text(spec.objective) else ""
        except Exception:
            pass
    if getattr(spec, "playbook", None):
        from oresme.harness.playbook import prompt_text
        fx += prompt_text(spec)
    return (f"Objective: {spec.objective}{fx}\nMaterial: {spec.material}\nFrame: {spec.frame_note}\n"
            f"Requirements:\n{reqs}\nLoad cases (fixed by harness):\n{lcs}")


def record_spec(hist: ProjectHistory, spec: ProjectSpec) -> None:
    """History entry that `installed_spec` (and the report) read back: the spec the measurements were judged against."""
    hist.record("spec", objective=spec.objective, material=spec.material, materials=getattr(spec, "materials", {}), supports_allowed=spec.supports_allowed,
                process=getattr(spec, "process", ""), cutter_dia_mm=getattr(spec, "cutter_dia_mm", None), draft_deg=getattr(spec, "draft_deg", None),
                sheet_thickness_mm=getattr(spec, "sheet_thickness_mm", None), k_factor=getattr(spec, "k_factor", None),
                requirements=[r.__dict__ for r in spec.requirements],
                load_cases=[c.__dict__ for c in spec.load_cases])


def run_agent(spec: ProjectSpec, provider: Provider, project: Path, max_steps: int = 25,
              on_event: Callable[[str], None] = lambda s: None, *, initial_script: str = "",
              initial_params: dict | None = None, context: str = "", ask_user=None, compact: bool = False) -> AgentResult:
    """initial_script/params/context let `oresme edit` start from an existing design (the user's version) plus a
    change request. They only seed the state; every measurement is still taken fresh by the tools."""
    project = Path(project)
    project.mkdir(parents=True, exist_ok=True)
    hist = ProjectHistory(project)
    st = DesignState(spec, get_material(spec.material), project)
    if initial_script:
        st.script, st.params = initial_script, {k: float(v) for k, v in (initial_params or {}).items()}
    tb = etools.ElecBox(st, hist) if spec.discipline == "electronics" else Toolbox(st, hist)
    tb.ask_fn = ask_user
    if compact:
        from .compact import compact_docs
        system = ("You are a text completion inside an external Python executor. Names below are NOT native Codex tools. "
                  "Return JSON; the parent application runs the requested tool. Never say tools are unavailable.\n"
                  "Use only the fixed engineering tools described below. Never change harness-owned requirements or claim measurements. "
                  "After design changes build, verify and finish.\n\n" + compact_docs(spec))
    else:
        doc = etools.DOC if spec.discipline == "electronics" else DOC
        system = SYSTEM.format(head=SYSTEM_HEAD[spec.discipline]) + (printing_rules(spec.material) if spec.discipline == "mechanical" and not getattr(spec, "process", "") else "") + (machine_rules(spec) if spec.discipline == "mechanical" else "") + manufacturing_rules(spec) + detail_rules_text(spec) + doc
    record_spec(hist, spec)
    initial_user = describe(spec) + (("\n\n" + context) if context else "") + "\n\nBegin."
    msgs = [Message("system", system), Message("user", initial_user)]
    last_tool_result = "No tool calls have run yet. Choose the first needed tool."
    steps = 0
    for steps in range(1, max_steps + 1):
        if compact:
            report = tb._report()
            failures = [f"- {f.requirement.id} {f.requirement.metric}: {f.status}" +
                        (f" (measured {f.measurement.value:.5g})" if f.measurement else " (missing current measurement)")
                        for f in report.failures()]
            report_text = f"{len(report.findings)-len(report.failures())}/{len(report.findings)} checks pass.\n" + ("\n".join(failures) if failures else "No current requirement failures.")
            stale = st.stale_keys()
            user = (describe(spec) + (("\n\n" + context) if context else "") +
                    "\n\nCURRENT DESIGN (complete source):\n" + (st.script or "<no design set>") +
                    "\nPARAMETERS: " + json.dumps(st.params, sort_keys=True) +
                    "\nCURRENT CHECKS:\n" + report_text +
                    "\nSTALE MEASUREMENTS (ignored): " + json.dumps(stale) +
                    "\nLAST TOOL RESULT:\n" + last_tool_result +
                    "\nReturn exactly one JSON object with tool and arguments_json (a JSON-encoded object).")
            call_msgs = [Message("system", system), Message("user", user)]
        else:
            call_msgs = msgs
        try:
            reply = provider.complete(call_msgs).text
        except ProviderError as exc:
            hist.record("provider_error", error=str(exc), step=steps)
            write_delivery(st, steps)  # preserve partial work on timeout or budget stop
            raise
        if compact:
            hist.record("model_turn", compact=True, step=steps,
                        messages=[{"role": m.role, "content": m.content} for m in call_msgs], reply=reply)
        else:
            msgs.append(Message("assistant", reply))
        call = parse_call(reply)
        if call is None:
            if compact:
                last_tool_result = ('Protocol error: expected JSON object {"tool":NAME,"arguments_json":"<JSON object>"}; '
                                    "arguments_json must decode to an object.")
            else:
                msgs.append(Message("user", 'Reply with exactly one ```tool block: {"tool": NAME, "args": {...}}.'))
            continue
        name, args = call
        on_event(f"step {steps}: {name}")
        result = tb.call(name, args)
        on_event(result.splitlines()[0] if result else "")
        if compact:
            last_tool_result = f"Result of {name}:\n{result}"
        else:
            msgs.append(Message("user", f"Result of {name}:\n{result}"))
        if st.delivered:
            break
    path = write_delivery(st, steps)
    return AgentResult(st.delivered, steps, st, path)
