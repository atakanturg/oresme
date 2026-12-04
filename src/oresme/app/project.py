"""Project lifecycle: create / edit / open / list. A project is a plain folder of native, editable files; Oresme's own
bookkeeping lives in <project>/.oresme/ and superseded versions in <project>/history/<timestamp>/."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Callable

from . import readback
from oresme.agent.freeform import is_freeform
from oresme.agent.runner import AgentResult, run_agent
from oresme.harness.intent import brief_to_objective
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec, specify_project
from oresme.providers.base import Message, Provider, ProviderError

DISCIPLINES = ("mechanical", "electronics")
APP_FOR = {"mechanical": "FreeCAD", "electronics": "KiCad"}
FREECADCMD = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"


class AppError(Exception):
    """Expected, user-facing problem (printed without a traceback)."""


# ---------------------------------------------------------------- helpers
def slugify(text: str, parent: Path) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    base = "-".join(words[:5])[:40].strip("-") or "project"
    slug, n = base, 2
    while (parent / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def classify(request: str, provider: Provider) -> str | None:
    prompt = ("Classify the engineering request. Reply with exactly one word: `mechanical` if it asks for a physical "
              "part/enclosure/bracket to be CAD modelled (FreeCAD), or `electronics` if it asks for a circuit/schematic "
              "(KiCad). If neither, reply `unknown`.")
    try:
        reply = provider.complete([Message("system", prompt), Message("user", request)]).text.lower()
    except ProviderError as e:
        raise AppError(f"the AI provider failed: {e}") from e
    hits = [d for d in DISCIPLINES if d in reply]
    return hits[0] if len(hits) == 1 else None


def electronics_spec(objective: str) -> ProjectSpec:
    """Start a free-form electronics request whose behavioural claims are registered by the agent."""
    return ProjectSpec(objective, "PLA", [], [], "", "electronics", None)


ELEC_CONTEXT = ("Free-form request: there is NO harness test fixture. Include your own sources (e.g. Simulation_SPICE:VDC), "
                "analysis lines and probes in set_circuit so `simulate` can show the behaviour. Simulation results here are "
                "gated only through `claim`: after simulate, register a claim for EVERY numeric behaviour in the request (finish needs at least one passing claim), plus ERC clean + netlist consistency.")


def files_for(discipline: str, basename: str) -> list[str]:
    if discipline == "mechanical":
        return ["design.py", "params.json", "design.step", "design.FCStd"]
    return ["design.json", f"{basename}.kicad_sch", f"{basename}.kicad_pcb", f"{basename}.kicad_pro"]


def kicad_pro(name: str) -> str:
    return json.dumps({"meta": {"filename": f"{name}.kicad_pro", "version": 3}, "schematic": {}, "sheets": [], "text_variables": {}}, indent=2)


def freecad_convert(step: Path, out: Path) -> bool:
    """Best effort: import the STEP into a FreeCAD document. Silent False on any problem."""
    exe = FREECADCMD
    if not Path(exe).exists() or not step.exists():
        return False
    script = out.parent / ".oresme_fc.py"
    script.write_text(
        "import os, FreeCAD, Import\n"
        "doc = FreeCAD.newDocument('design')\n"
        "Import.insert(os.environ['ORESME_STEP'], doc.Name)\n"
        "doc.recompute()\n"
        "doc.saveAs(os.environ['ORESME_OUT'])\n")
    try:
        subprocess.run([exe, str(script)], capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                       env={**os.environ, "ORESME_STEP": str(step), "ORESME_OUT": str(out)})
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        script.unlink(missing_ok=True)
    return out.exists() and out.stat().st_size > 0


def freecad_export_step(fcstd: Path, out: Path) -> bool:
    """Best effort: export the visible shapes of a FreeCAD document to STEP. Silent False on any problem."""
    if not Path(FREECADCMD).exists() or not fcstd.exists():
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    script = out.parent / ".oresme_fc_export.py"
    script.write_text(
        "import os, FreeCAD, Import\n"
        "doc = FreeCAD.openDocument(os.environ['ORESME_FCSTD'])\n"
        "objs = [o for o in doc.Objects if getattr(o, 'Shape', None) is not None and not o.Shape.isNull() and not o.InList]\n"
        "Import.export(objs, os.environ['ORESME_OUT'])\n")
    try:
        subprocess.run([FREECADCMD, str(script)], capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                       env={**os.environ, "ORESME_FCSTD": str(fcstd), "ORESME_OUT": str(out)})
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        script.unlink(missing_ok=True)
    return out.exists() and out.stat().st_size > 0


def open_in_app(project: Path, st: dict, runner=subprocess.run) -> str | None:
    """Open the main file in the matching desktop app (macOS). Returns the command shown, or None if skipped."""
    if st["discipline"] == "mechanical":
        main = project / ("design.FCStd" if (project / "design.FCStd").exists() else "design.step")
    else:
        main = project / f"{st['basename']}.kicad_pro"
    if not main.exists():
        return None
    if sys.platform != "darwin":
        return None
    cmd = ["open", "-a", APP_FOR[st["discipline"]], str(main)]
    try:
        runner(cmd, capture_output=True, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return " ".join(cmd)


# ---------------------------------------------------------------- state
def state_path(project: Path) -> Path:
    return project / ".oresme" / "state.json"


def load_state(project: Path) -> dict:
    p = state_path(project)
    if not p.exists():
        raise AppError(f"{project} is not an Oresme project (no .oresme/state.json)")
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise AppError(f"{p} is corrupt: {e}") from e


def save_state(project: Path, st: dict) -> None:
    path = state_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_text(json.dumps(st, indent=2), encoding="utf-8")
        staged.replace(path)


def hashes(project: Path, st: dict) -> dict[str, str]:
    return {n: sha(project / n) for n in files_for(st["discipline"], st["basename"]) if (project / n).exists()}


def user_changes(project: Path, st: dict) -> list[str]:
    """Tracked files whose content differs from what Oresme last wrote (i.e. the user edited or removed them)."""
    out = []
    for n, h in st.get("files", {}).items():
        p = project / n
        if not p.exists():
            out.append(f"{n} (deleted)")
        elif sha(p) != h:
            out.append(n)
    return out


def resolve(name: str, cfg: dict) -> Path:
    from .config import projects_dir
    for cand in (Path(name).expanduser(), projects_dir(cfg) / name):
        if (cand / ".oresme" / "state.json").exists():
            return cand.resolve()
    raise AppError(f"no Oresme project {name!r}. Try `oresme list`.")


# ---------------------------------------------------------------- delivery
def install(project: Path, res: AgentResult, st: dict, on_event, spec: ProjectSpec | None = None,
            extra_report: str = "") -> None:
    """Copy the agent's deliverables into the project as native files, archiving what they replace."""
    dis, base = st["discipline"], st["basename"]
    dl = res.report_path.parent
    stamp = time.strftime("%Y%m%d-%H%M%S")
    hist = project / "history" / stamp
    n = 1
    while hist.exists():
        n += 1
        hist = project / "history" / f"{stamp}-{n}"
    native = ({name: name for name in ("design.py", "params.json", "design.step", "robot.json",
                                       "materials.json", "parts.json", "mech.json", "bom.json", "BOM.csv",
                                       "frame.json", "cut_list.csv")}
              if dis == "mechanical" else {"design.json": "design.json", "design.kicad_sch": f"{base}.kicad_sch",
                                           "design.kicad_pcb": f"{base}.kicad_pcb"})
    native["TEST_PLAN.md"] = "TEST_PLAN.md"
    pro = project / f"{base}.kicad_pro"
    keep_settings = dis == "electronics" and pro.is_file()
    obsolete = [*native.values(), "REPORT.md", "export", "print", "PRINT.md"]
    if dis == "mechanical":
        obsolete.append("design.FCStd")
    with TemporaryDirectory(prefix=".install-", dir=project) as temp:
        stage = Path(temp)
        installed = []
        for src, dst in native.items():
            if (dl / src).is_file():
                shutil.copy2(dl / src, stage / dst)
                installed.append(dst)
        if dis == "mechanical" and "design.step" in installed:
            converted = stage / "design.FCStd"
            if freecad_convert(stage / "design.step", converted) and converted.is_file():
                installed.insert(installed.index("design.step") + 1, converted.name)
        elif dis == "electronics" and f"{base}.kicad_sch" in installed and not keep_settings:
            (stage / pro.name).write_text(kicad_pro(base))
            installed.insert(installed.index(f"{base}.kicad_sch") + 1, pro.name)

        report = (dl / "REPORT.md").read_text()
        report = report.split("\n## Files\n", 1)[0] + "\n## Files\n\n" + "\n".join(f"- {x}" for x in installed) + "\n"
        if is_freeform(res.state):
            gated = any(r.id.startswith("CLAIM-") for r in res.state.spec.requirements)
            report += "\n## Scope of verification (oresme app)\n\n"
            report += ("- The design agent wrote the CLAIM-n requirements and the simulation bench. The requirement rows show the evidence for each claim.\n"
                       if gated else "- Verification of this free-form request requires a qualifying simulation claim, KiCad ERC and netlist equality.\n")
        report += manual_section(spec) + (f"\n## Hand edits (oresme app)\n\n{extra_report}\n" if extra_report else "")
        report += st.get("assumptions_md") or ""
        (stage / "REPORT.md").write_text(report)
        archived = []
        published = []
        try:
            for name in obsolete:
                old = project / name
                if old.exists() or old.is_symlink():
                    hist.mkdir(parents=True, exist_ok=True)
                    old.replace(hist / name)
                    archived.append(name)
            if keep_settings:
                hist.mkdir(parents=True, exist_ok=True)
                shutil.copy2(pro, hist / pro.name)
            for name in [*installed, "REPORT.md"]:
                (stage / name).replace(project / name)
                published.append(name)
        except OSError:
            for name in reversed(published):
                (project / name).replace(stage / name)
            for name in reversed(archived):
                (hist / name).replace(project / name)
            if hist.exists():
                shutil.rmtree(hist)
            raise
    if hist.exists():
        on_event(f"previous versions kept in {hist.relative_to(project)}/")


def manual_section(spec: ProjectSpec | None) -> str:
    if spec is None:
        return ""
    out = ""
    if spec.manual_checks:
        out += ("\n## Manual checks (not verified by software)\n\n"
                "These needs could not be expressed as a measurable metric. Check them yourself.\n\n"
                + "\n".join(f"- {m['text']} ({m['reason']})" for m in spec.manual_checks) + "\n")
    if not [r for r in spec.requirements if r.metric not in ("is_valid", "solid_count")] and spec.discipline == "mechanical":
        out += ("\n## Scope of verification (oresme app)\n\n- Nothing you asked for could be measured by software. "
                "Only geometric validity (valid, single solid) was checked, so VERIFIED says little about whether the part does its job.\n")
    return out


def summarize(project: Path, res: AgentResult, st: dict) -> str:
    rep = (project / "REPORT.md").read_text()
    status = re.search(r"\*\*Status: (.*?)\*\*", rep)
    lines = [status.group(1) if status else ('VERIFIED' if res.delivered else 'NOT VERIFIED')]
    blk = re.search(r"## Requirements and hard process rules\s*```\n(.*?)```", rep, re.S)
    if blk:
        lines += ["Checked:"] + [f"  {l}" for l in blk.group(1).strip().splitlines()]
    lim = re.search(r"## Assumptions and limits\s*\n(.*?)\n## ", rep, re.S)
    if lim:
        lines += ["Still unproven / limits:"] + [f"  {l}" for l in lim.group(1).strip().splitlines() if l.startswith("-")]
    adv = re.search(r"## Advisories \(non-blocking\)\s*\n(.*?)\n## ", rep, re.S)
    if adv and "- none" not in adv.group(1):
        lines += ["Advisories:"] + [f"  {l}" for l in adv.group(1).strip().splitlines() if l.startswith("-")]
    man = re.search(r"## Manual checks \(not verified by software\)\s*\n(.*?)(?=\n## |\Z)", rep, re.S)
    if man:
        lines += ["Manual checks (NOT verified by software, please check yourself):"] + [
            f"  {l}" for l in man.group(1).strip().splitlines() if l.startswith("-")]
    if "Nothing you asked for could be measured" in rep:
        lines.append("Warning: nothing you asked for could be measured by software; only validity (valid, single solid) was checked.")
    ed = re.search(r"## Hand edits \(oresme app\)\s*\n(.*?)(?=\n## |\Z)", rep, re.S)
    if ed:
        lines += ["Hand edits:"] + [f"  {l}" for l in ed.group(1).strip().splitlines()]
    if is_freeform(res.state):
        lines.append("The design agent wrote the CLAIM-n requirements and the simulation bench. Review both in the report."
                     if any(r.id.startswith("CLAIM-") for r in res.state.spec.requirements) else
                     "Verification still requires a qualifying simulation claim for the behavioural goal.")
    asm = re.search(r"## Assumptions made on your behalf\s*\n(.*?)(?=\n## |\Z)", rep, re.S)
    if asm:
        lines += ["ASSUMPTIONS made on your behalf (not in your request):"] + [f"  {l}" for l in asm.group(1).strip().splitlines() if l.startswith("-")]
    lines.append(f"Full report: {project / 'REPORT.md'}")
    return "\n".join(lines)


# ---------------------------------------------------------------- run
@dataclass
class Outcome:
    project: Path
    result: AgentResult
    summary: str
    opened: str | None = None
    notes: list[str] = field(default_factory=list)


def _record(project: Path, st: dict, res: AgentResult, kind: str) -> None:
    st["files"] = hashes(project, st)
    st.setdefault("runs", []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                      "delivered": res.delivered, "steps": res.steps,
                                      "directory": res.state.project.name})
    save_state(project, st)


def create(request: str, provider: Provider, parent: Path, discipline: str | None = None, max_steps: int = 25,
           ask: Callable[[str], str] | None = None, on_event=print, no_open: bool = False,
           opener=subprocess.run, provider_name: str = "", fit: Path | None = None, plan: str = "off",
           fit_projects: list[Path] | None = None, brief=None, synth: list[dict] | None = None,
           fit_interfaces: list[dict] | None = None) -> Outcome:
    """brief: an already compiled Brief (skips planning). synth: harness-owned case entries (see harness/cases.py) for a subsystem child."""
    if brief is None and plan in ("ask", "auto"):
        from . import plan as planner
        brief = planner.plan(request, provider, plan, ask, on_event)
    if brief is not None:
        synth = [c for c in brief.cases] if synth is None else synth
        if not discipline and not fit:
            discipline = next((d for d in brief.disciplines if d in DISCIPLINES), None)
        request = brief_to_objective(brief)
    dis = "mechanical" if fit else discipline or classify(request, provider)
    if dis is None:
        if ask is None:
            raise AppError("could not tell whether this is a mechanical part or a circuit; pass --discipline mechanical|electronics")
        a = ask("Is this a (m)echanical part or an (e)lectronics circuit? ").strip().lower()
        dis = {"m": "mechanical", "e": "electronics"}.get(a[:1])
        if dis is None:
            raise AppError("please answer m or e")
    on_event(f"discipline: {dis}")
    if (parent / "pyproject.toml").exists() or (parent / ".git").exists():
        raise AppError(f"{parent} looks like a source repository, not a projects folder; "
                       "choose another with `oresme setup --projects-dir ~/Oresme-projects`")
    parent.mkdir(parents=True, exist_ok=True)
    slug = slugify(brief.prompt if brief is not None else request, parent)
    project = parent / slug
    spec = _spec(dis, request, provider)
    project.mkdir()
    fixtures = _board_fixture(fit, project) if fit else []
    for k, dep in enumerate(fit_projects or []):
        fixtures += _dep_fixture(dep, project, len(fixtures), fit_interfaces[k] if fit_interfaces and k < len(fit_interfaces) else None)
    if fit_projects and dis == "electronics":
        # an electronics child produces no 3D geometry, so a measured FIT gate could never run (it would sit UNMEASURED and fail the child forever)
        for f in fixtures:
            spec.manual_checks.append({"text": f"physical fit of the electronics against {f['name']}",
                                       "reason": "electronics project has no 3D geometry; verify at integration/assembly"})
    elif fit_projects:
        for f in fixtures:
            spec.requirements.append(Requirement(f"FIT-{f['name']}", f"nothing in the design overlaps {f['name']}", "asm_interference_mm3", "<=", 0.5, "mm3"))
    spec.fixtures = fixtures
    if (synth or (brief is not None and brief.spec_fields)) and dis != "electronics":
        from oresme.harness.cases import apply_to_spec
        n_syn = apply_to_spec(spec, synth, (brief.spec_fields if brief is not None else None) or {})
        if n_syn:
            on_event(f"{n_syn} harness-owned requirement(s) from {len([c for c in synth if c['kind'] != 'spec_fields'])} synthesized case(s)")
    if fixtures and fit:
        spec.requirements.append(Requirement("FIT-1", "nothing in the design overlaps the board", "asm_interference_mm3", "<=", 0.5, "mm3"))
        on_event(f"fitting around the board from {fit.name} (fixture 'board'); fit is measured as pair_gap/pair_interference@<your part>|board")
    if spec.manual_checks:
        on_event(f"{len(spec.manual_checks)} requirement(s) cannot be measured by software and are listed as manual checks: "
                 + "; ".join(m["text"] for m in spec.manual_checks))
    st = {"version": 1, "discipline": dis, "request": request, "changes": [], "provider": provider_name,
          "basename": slug if dis == "electronics" else "design", "files": {}, "runs": [], "fixtures": fixtures,
          "synth": synth or [], "spec_fields": (brief.spec_fields if brief is not None else {})}
    if brief is not None:
        from oresme.harness.intent import assumptions_section
        from .plan import write_brief
        st["initial_objective"] = request
        st["request"] = brief.prompt
        st["assumptions_md"] = assumptions_section(brief)
        write_brief(project, brief)
        (project / ".oresme").mkdir(exist_ok=True)
        (project / ".oresme" / "brief.json").write_text(json.dumps(brief.to_dict(), indent=2))
        spec.manual_checks += [m for m in brief.manual_checks if m["text"] not in [x["text"] for x in spec.manual_checks]]
    save_state(project, st)
    res = _run(project, spec, provider, max_steps, on_event, dis, "", "", _manual_ctx(spec), ask)
    install(project, res, st, on_event, spec)
    _record(project, st, res, "new")
    return _finish(project, st, res, no_open, opener)


def step_bbox(step: Path) -> tuple[list[float], list[float]] | None:
    """(min, max) corner of a STEP file via build123d, or None when it cannot be read (callers then keep the shared origin)."""
    try:
        from build123d import import_step
        bb = import_step(str(step)).bounding_box()
        return [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]
    except Exception:   # noqa: BLE001 - optional geometry kernel / unreadable file
        return None


def placement(step: Path, iface: dict | None) -> tuple[list[float], str]:
    """Fixture position (and why) from the parent's declared interface frame. An explicit iface['frame']['pos'] wins; otherwise by kind:
    fit -> the part sits inside the child's pocket (bbox min at wall + board clearance), mount -> bbox min on the child's origin,
    clearance/others or no info -> the shared origin (legacy assumption, stated)."""
    if iface and isinstance(iface.get("frame"), dict) and len(iface["frame"].get("pos") or []) == 3:
        return [float(x) for x in iface["frame"]["pos"]], "declared interface frame"
    kind = (iface or {}).get("kind")
    bb = step_bbox(step) if kind in ("fit", "mount") else None
    if bb is None:
        return [0.0, 0.0, 0.0], "shared origin (no interface frame known)"
    lo = bb[0]
    if kind == "fit":
        from oresme.harness.intent import load_defaults
        ep = load_defaults()["objects"]["enclosure"]["params"]
        inset, floor = ep["wall_mm"]["value"] + ep["board_clearance_mm"]["value"], ep["wall_mm"]["value"] + ep["board_clearance_mm"]["value"]
        return [round(inset - lo[0], 3), round(inset - lo[1], 3), round(floor - lo[2], 3)], "fit interface: bbox min placed at wall + board clearance"
    return [round(-lo[0], 3), round(-lo[1], 3), round(-lo[2], 3)], "mount interface: bbox min on the child's origin"


def _dep_fixture(src: Path, project: Path, n: int, iface: dict | None = None) -> list[dict]:
    """Another subsystem project as a harness-owned fixture: its board STEP (electronics) or design.step (mechanical)."""
    if list(src.glob("*.kicad_pcb")):
        fx = _board_fixture(src, project)
        fx[0]["name"] = f"board{n or ''}"
        fx[0]["pos"], fx[0]["placement"] = placement(Path(fx[0]["step"]), iface)
        return fx
    if not (src / "design.step").exists():
        raise AppError(f"{src.name} has no design.step to fit around")
    dst = project / "fixtures"
    dst.mkdir(exist_ok=True)
    name = re.sub(r"\W+", "_", src.name)[:20]
    shutil.copy2(src / "design.step", dst / f"{name}.step")
    pos, why = placement(dst / f"{name}.step", iface)
    return [{"name": name, "step": str((dst / f"{name}.step").resolve()), "pos": pos, "placement": why}]


def _board_fixture(src: Path, project: Path) -> list[dict]:
    """The routed board of another project, as a harness-owned STEP fixture an enclosure must fit around."""
    from oresme.export import export_project
    step = src / "export" / "board.step"
    if not step.exists():
        if not list(src.glob("*.kicad_pcb")):
            raise AppError(f"{src.name} has no PCB layout to fit around (ask for a layout there first)")
        export_project(src)
    if not step.exists():
        raise AppError(f"could not export a board STEP from {src.name}")
    dst = project / "fixtures"
    dst.mkdir(exist_ok=True)
    shutil.copy2(step, dst / "board.step")
    return [{"name": "board", "step": str((dst / "board.step").resolve()), "pos": [0, 0, 0]}]


def _spec(dis: str, objective: str, provider: Provider) -> ProjectSpec:
    if dis == "electronics":
        return electronics_spec(objective)
    try:
        return specify_project(objective, provider, repair=True)
    except (ProviderError, ValueError, KeyError) as e:
        raise AppError(f"could not turn the request into a checkable spec: {e}") from e


def _manual_ctx(spec: ProjectSpec) -> str:
    if not spec.manual_checks:
        return ""
    return ("Manual checks (NOT measured by any tool; the user will check them, but design toward them): "
            + "; ".join(m["text"] for m in spec.manual_checks))


def _run(project, spec, provider, max_steps, on_event, dis, script, params, ctx, ask=None) -> AgentResult:
    runs = project / ".oresme" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=runs))
    context = "\n\n".join(x for x in (ctx, ELEC_CONTEXT if dis == "electronics" else "") if x)
    try:
        return run_agent(spec, provider, work, max_steps, on_event=lambda m: on_event("  " + m),
                         initial_script=script, initial_params=params, context=context, ask_user=ask)
    except ProviderError as e:
        raise AppError(f"the AI provider failed: {e}") from e


def _finish(project, st, res, no_open, opener) -> Outcome:
    out = Outcome(project, res, summarize(project, res, st))
    if not no_open:
        out.opened = open_in_app(project, st, opener)
    return out


def _mtime(project: Path, names) -> float:
    return max([(project / n).stat().st_mtime for n in names if (project / n).exists()] or [0.0])


def _plain(changed: list[str]) -> set[str]:
    return {c.split(" ")[0] for c in changed if not c.endswith("(deleted)")}


def _read_back_circuit(project: Path, base: str, script: str, on_event) -> tuple[str, str]:
    """User saved the .kicad_sch: rebuild design.json from KiCad's own netlist. Returns (script, note)."""
    try:
        prev = json.loads(script)
    except json.JSONDecodeError:
        prev = {}
    try:
        design, notes = readback.design_from_schematic(project / f"{base}.kicad_sch", prev)
    except readback.ReadbackError as e:
        msg = (f"could not read your KiCad edits back: {e}. Your saved schematic is kept in history/ and the change "
               "continues from design.json (so those schematic edits will not be in the new version).")
        on_event("note: " + msg)
        return script, msg
    for n in notes:
        on_event("note: " + n)
    n_parts = len(design["circuit"]["parts"])
    note = (f"design.json was rebuilt from KiCad's netlist of your edited {base}.kicad_sch ({n_parts} parts); "
            "your schematic is archived in history/ before it is replaced.")
    on_event(note)
    return json.dumps(design, sort_keys=True, indent=2), note


def _mech_base_geometry(project: Path, changed: list[str], on_event) -> tuple[Path | None, str]:
    """User changed the STEP or the FCStd by hand: pick a STEP of THEIR geometry (kept stable under .oresme/base/)."""
    names = _plain(changed)
    src: Path | None = None
    if "design.step" in names:
        src = project / "design.step"
    elif "design.FCStd" in names:
        tmp = project / ".oresme" / "base" / "_from_fcstd.step"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        if freecad_export_step(project / "design.FCStd", tmp):
            src = tmp
        else:
            on_event("note: could not export your edited design.FCStd to STEP (is FreeCAD installed?); "
                     "export it from FreeCAD as design.step and run edit again. The edit continues from design.py.")
            return None, ""
    if src is None:
        return None, ""
    dst_dir = project / ".oresme" / "base"
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"user-{time.strftime('%Y%m%d-%H%M%S')}-{sha(src)[:8]}.step"
    shutil.copy2(src, dst)
    if src.parent == dst_dir:
        src.unlink(missing_ok=True)
    note = ("your hand-edited geometry (" + ("design.step" if "design.step" in names else "design.FCStd") + ") is the base of this edit. "
            "The new version is no longer purely parametric: design.py starts from import_step() of that geometry, "
            "so params.json no longer drives the shape.")
    on_event("note: " + note)
    return dst, note


def edit(project: Path, change: str, provider: Provider, max_steps: int = 25, on_event=print,
         no_open: bool = False, opener=subprocess.run) -> Outcome:
    st = load_state(project)
    dis, base = st["discipline"], st["basename"]
    changed = user_changes(project, st)
    if changed:
        on_event(f"you edited by hand since the last run: {', '.join(changed)}")
        on_event("your versions are the base for this change and are archived under history/ before anything is replaced.")
    script_file = "design.py" if dis == "mechanical" else "design.json"
    sp = project / script_file
    if not sp.exists():
        raise AppError(f"{script_file} is missing; restore it (see history/) before editing")
    script = sp.read_text()
    params: dict = {}
    if dis == "mechanical" and (project / "params.json").exists():
        try:
            params = json.loads((project / "params.json").read_text())
        except json.JSONDecodeError as e:
            raise AppError(f"params.json is not valid JSON ({e}); fix it and retry") from e
    if dis == "electronics":
        try:
            json.loads(script)
        except json.JSONDecodeError as e:
            raise AppError(f"design.json is not valid JSON ({e}); fix it and retry") from e
    names = _plain(changed)
    handnote = ""
    extra = ""
    if dis == "electronics" and f"{base}.kicad_sch" in names:
        if script_file in names and _mtime(project, [script_file]) > _mtime(project, [f"{base}.kicad_sch"]):
            on_event(f"note: design.json is newer than your schematic; using design.json (schematic kept in history/).")
        else:
            script, handnote = _read_back_circuit(project, base, script, on_event)
    elif dis == "mechanical" and names & {"design.step", "design.FCStd"}:
        if "design.py" in names and _mtime(project, ["design.py"]) > _mtime(project, ["design.step", "design.FCStd"]):
            on_event("note: design.py is newer than your geometry edits; using design.py (geometry kept in history/).")
        else:
            baseline, handnote = _mech_base_geometry(project, changed, on_event)
            if baseline is not None:
                script = f"from build123d import *\nresult = import_step({str(baseline)!r})\n"
                params = {}
                extra = (f"The user edited the geometry by hand in FreeCAD. Their geometry is the STEP file {baseline} (absolute path). "
                         "Your script MUST begin with `result = import_step(<that path>)` and apply the change on top of it "
                         "(the original parametric script is no longer the source of truth).\n")
    geom = [c for c in changed if c.split(" ")[0] not in (script_file, "params.json")] if not handnote else []
    if geom:
        on_event(f"note: hand edits to {', '.join(geom)} cannot be read back into the parametric source; "
                 f"they will be preserved in history/ but the new version is regenerated from {script_file}.")
    origin = "including the user's own hand edits" if changed else "unchanged since last run"
    ctx = (f"EDIT of an existing design ({origin}).\n{extra}"
           f"Current {script_file}:\n```\n{script}\n```\n" + (f"Current params.json: {json.dumps(params)}\n" if dis == "mechanical" else "")
           + f"CHANGE REQUEST: {change}\nKeep everything the user did not ask to change, including their manual edits. "
           "Start with set_design/set_circuit using the modified version of the current design, then verify.")
    objective = "\n".join([st.get("initial_objective") or st["request"]] +
                          [f"Change: {c}." for c in st.get("changes", [])] + [f"Change: {change}."])
    spec = _spec(dis, objective, provider)
    spec.fixtures = st.get("fixtures", [])
    if (st.get("synth") or st.get("spec_fields")) and dis != "electronics":
        from oresme.harness.cases import apply_to_spec
        apply_to_spec(spec, st.get("synth") or [], st.get("spec_fields"))
    if spec.manual_checks:
        ctx += "\n" + _manual_ctx(spec)
    res = _run(project, spec, provider, max_steps, on_event, dis, script, params, ctx)
    produced = res.report_path and (res.report_path.parent / ("design.step" if dis == "mechanical" else "design.kicad_sch")).exists()
    if not produced:
        raise AppError("the agent did not produce a buildable design; your project was left untouched "
                       f"(details: {res.report_path})")
    st["changes"].append(change)
    install(project, res, st, on_event, spec, handnote)
    _record(project, st, res, "edit")
    o = _finish(project, st, res, no_open, opener)
    if handnote:
        o.notes.append(handnote)
    return o


def list_projects(parent: Path) -> list[dict]:
    rows = []
    if parent.exists():
        for d in sorted(parent.iterdir()):
            sp = d / ".oresme" / "state.json"
            if sp.exists():
                try:
                    s = json.loads(sp.read_text())
                except json.JSONDecodeError:
                    continue
                last = (s.get("runs") or [{}])[-1]
                rows.append({"name": d.name, "discipline": s.get("discipline", "?"), "delivered": last.get("delivered"),
                             "when": last.get("t", ""), "request": s.get("request", "")})
    return rows
