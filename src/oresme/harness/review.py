"""Design review / critic stage. Deterministic checklist over a delivered project + one optional LLM critique that may only
propose concrete, tool-checkable follow-ups (it can never claim a result). Output: REVIEW.md with one-click follow-up prompts."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from oresme.providers.base import Message, Provider, ProviderError

from .intent import Brief, _extract, _str

# tool-checkable follow-up kinds the critique may name (each is something the harness can actually run)
FOLLOWUP_TOOLS = {"modal": "modal analysis (first resonance)", "fea": "static FEA load case", "thermal": "steady thermal case",
                  "print": "print_check / orient / slice", "fit": "ISO 286 fit", "stackup": "tolerance stack-up",
                  "assembly": "assembly interference / gap check", "edit": "geometry change then re-verify"}
_HW_WORDS = ("enclosure", "case", "housing", "lid", "box", "mount", "bracket", "holder", "stand")
_HW_FEATURES = ("hole", "boss", "standoff", "screw", "insert", "ear", "tab", "m3", "fastener", "snap", "slot")

CRITIQUE_PROMPT = f"""You review a delivered CAD/electronics project. Reply with ONLY JSON:
{{"followups":[{{"tool":"one of {sorted(FOLLOWUP_TOOLS)}","prompt":"imperative change/check request, <=140 chars","why":"<=100 chars"}}]}}
At most 4 items. Never state or assume any result or number as fact; only propose checks/changes that a tool can run."""


@dataclass
class Review:
    project: str
    checklist: list[dict] = field(default_factory=list)     # {area, status ok|warn|open, text}
    followups: list[dict] = field(default_factory=list)     # {prompt, why, source deterministic|critique, tool}
    rejected: list[str] = field(default_factory=list)

    def markdown(self) -> str:
        o = [f"# Design review: {self.project}", "", "Deterministic checklist over REPORT.md, the brief and the source. "
             "Nothing here is a measurement; items marked open were not verified by software.", ""]
        for area in dict.fromkeys(c["area"] for c in self.checklist):
            o += [f"## {area}"] + [f"- [{c['status']}] {c['text']}" for c in self.checklist if c["area"] == area] + [""]
        o += ["## What to improve next", ""]
        o += [f"{n}. {f['prompt']}  \n   why: {f['why']}  \n   run: `oresme edit {_q(f['prompt'])}`  ({f['source']})" for n, f in enumerate(self.followups, 1)] or ["- nothing flagged"]
        if self.rejected:
            o += ["", "## Critique items rejected (not tool-checkable or claimed results)"] + [f"- {r}" for r in self.rejected]
        return "\n".join(o) + "\n"


def _q(s: str) -> str:
    return '"' + s.replace('"', "'") + '"'


def _section(rep: str, title: str) -> list[str]:
    m = re.search(rf"## {re.escape(title)}[^\n]*\n(.*?)(?=\n## |\Z)", rep, re.S)
    return [l[2:].strip() for l in m.group(1).splitlines() if l.startswith("- ")] if m else []


def load_brief(project: Path) -> Brief | None:
    p = project / ".oresme" / "brief.json"
    try:
        return Brief.from_dict(json.loads(p.read_text())) if p.exists() else None
    except (json.JSONDecodeError, TypeError):
        return None


def review_project(project: Path, provider: Provider | None = None) -> Review:
    st = json.loads((project / ".oresme" / "state.json").read_text())
    rep = (project / "REPORT.md").read_text() if (project / "REPORT.md").exists() else ""
    brief = load_brief(project)
    src = ""
    for n in ("design.py", "design.json"):
        if (project / n).exists():
            src = (project / n).read_text().lower()
    r = Review(project.name)
    add = lambda area, status, text: r.checklist.append({"area": area, "status": status, "text": text})   # noqa: E731
    fu = lambda prompt, why, tool="edit": r.followups.append({"prompt": prompt, "why": why, "source": "deterministic", "tool": tool})   # noqa: E731
    status = re.search(r"\*\*Status: (.*?)\*\*", rep)
    add("Delivery", "ok" if status and status.group(1).startswith("VERIFIED") else "warn", status.group(1) if status else "no REPORT.md status found")
    # requirements coverage vs brief
    if brief:
        block = (re.search(r"## Requirements and hard process rules\s*```\n(.*?)```", rep, re.S) or [None, ""])[1]
        for q in brief.requirements:
            if "metric" in q:
                base = q["metric"].split("@")[0]
                covered = base.lower() in block.lower() or q["text"].lower()[:30] in block.lower()
                add("Requirements coverage", "ok" if covered else "warn",
                    f"{q['id']} [{q['provenance']}] {q['text']}: " + ("appears in the verified requirement block" if covered else "NOT found in the verified requirement block (may be unchecked)"))
        for m in brief.manual_checks:
            add("Unverified items", "open", f"{m['text']} ({m['reason']})")
        for a in brief.assumptions:
            add("Assumed on your behalf", "open", a)
        if brief.needs_physical_test:
            add("Unverified items", "open", "brief flags this design as needing a physical test")
        for i in brief.interfaces:
            ok = any(i["kind"] in ("fit", "mount", "clearance") and (f.get("name") or "") for f in st.get("fixtures", []))
            add("Interfaces", "ok" if ok else "open", f"{i['a']} <-> {i['b']} ({i['kind']}): " + ("a fixture-based fit check exists" if ok else "no harness fixture checks this interface"))
            if not ok:
                fu(f"add a fit check for the {i['a']}/{i['b']} interface ({i['detail'] or i['kind']})", "interface is not measured", "assembly")
    for t in _section(rep, "Manual checks (not verified by software)"):
        add("Unverified items", "open", t)
    for t in _section(rep, "Assumptions and limits"):
        add("Assumed evidence", "open" if "assum" in t.lower() or "not" in t.lower() else "warn", t)
    for t in re.findall(r"^\s*(?:PASS|FAIL)\s+\S+:.*\[(?:assumed)[^\]]*\]", rep, re.M):
        add("Assumed evidence", "warn", "a passing line rests on an ASSUMED value: " + t[:100])
    for t in _section(rep, "Advisories (non-blocking)"):
        if t.lower() != "none":
            add("Printability / DFM", "warn", t)
            fu(f"address the advisory: {t[:100]}", "reported by the DFM/print checks")
    if st.get("discipline") == "mechanical":
        text = (st.get("request", "") + " " + (brief.goal if brief else "")).lower()
        if any(w in text for w in _HW_WORDS) and not any(w in src for w in _HW_FEATURES):
            add("Missing hardware", "warn", "no holes, bosses, standoffs, ears or fastener features found in design.py for a part that sounds like it mounts or encloses something")
            fu("add mounting ears with M3 clearance holes and re-run the checks", "no fastening features detected")
        if "board" in text or st.get("fixtures"):
            if "standoff" not in src and "boss" not in src:
                add("Missing hardware", "warn", "a board is involved but no standoffs/bosses were found in the source")
                fu("add M3 standoffs under the board mounting holes", "board support missing")
        if not any(w in rep.lower() for w in ("modal", "first_mode", "resonan")) and any(w in text for w in ("arm", "motor", "vibrat", "fan")):
            fu("run a modal check: first resonance must be above the drive frequency", "moving/driven part without a resonance check", "modal")
        if "print_check" not in rep and "printable" not in rep.lower() and (st.get("request") or ""):
            fu("run print_check on the final part and report supports and bridges", "printability not checked", "print")
    if provider is not None:
        _critique(r, provider, st, rep, brief)
    seen, uniq = set(), []
    for f in r.followups:
        if f["prompt"].lower() not in seen:
            seen.add(f["prompt"].lower())
            uniq.append(f)
    r.followups = uniq[:8]
    return r


_CLAIM = re.compile(r"\b(passes|verified|safe|is fine|will hold|meets|already)\b|\d+(\.\d+)?\s*(mpa|n\.m|nm|hz|mm|g|c)\b", re.I)


def _critique(r: Review, provider: Provider, st: dict, rep: str, brief: Brief | None) -> None:
    ctx = {"request": st.get("request"), "report_excerpt": rep[:2500], "brief_goal": brief.goal if brief else ""}
    try:
        d = _extract(provider.complete([Message("system", CRITIQUE_PROMPT), Message("user", json.dumps(ctx))]).text)
    except ProviderError:
        r.rejected.append("critique call failed or returned no JSON")
        return
    for f in d.get("followups", []) if isinstance(d.get("followups"), list) else []:
        if not isinstance(f, dict):
            continue
        tool, prompt, why = _str(f.get("tool")).lower(), _str(f.get("prompt")), _str(f.get("why"))
        if tool not in FOLLOWUP_TOOLS or not prompt:
            r.rejected.append(f"{prompt or f} (unknown tool {tool!r})")
        elif _CLAIM.search(prompt) or _CLAIM.search(why):
            r.rejected.append(f"{prompt} (states a result or number instead of proposing a check)")
        else:
            r.followups.append({"prompt": prompt[:160], "why": why[:120], "source": "critique", "tool": tool})
