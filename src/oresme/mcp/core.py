"""MCP-independent service layer: project lifecycle, tool dispatch to the existing tool box, the server-side finish gate and renders.

Nothing here measures anything itself. Every measurement comes from agent/tools.py or agent/etools.py (`BaseBox.call`), which are the
only writers of the ledger; `finish` runs the box's own gate (`BaseBox.t_finish`) and only then writes and installs the delivery."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .session import Session, SessionError

EXCLUDED_TOOLS = {"ask_user", "finish"}   # ask_user: the host asks its user directly; finish: wrapped by Service.finish
MAX_TEXT = 6000


def project_root() -> Path:
    """Base for relative project paths and new projects: ORESME_MCP_ROOT > CLAUDE_PROJECT_DIR (set for plugin servers) > cwd."""
    for k in ("ORESME_MCP_ROOT", "CLAUDE_PROJECT_DIR"):
        if os.environ.get(k):
            return Path(os.environ[k]).expanduser()
    return Path.cwd()


def box_tools() -> dict[str, list]:
    """{tool name: [tool box classes that implement it]} for every t_* method of the mechanical and electronics boxes."""
    from oresme.agent.etools import ElecBox
    from oresme.agent.tools import Toolbox
    out: dict[str, list] = {}
    for cls in (Toolbox, ElecBox):
        for n in dir(cls):
            if n.startswith("t_") and n[2:] not in EXCLUDED_TOOLS:
                out.setdefault(n[2:], []).append(cls)
    return out


def tool_doc(name: str) -> str:
    """The tool's entry from the agent's own documentation (agent/tools.DOC, agent/etools.DOC), so both front ends describe tools identically."""
    from oresme.agent import etools, tools
    for doc in (tools.DOC, etools.DOC):
        for e in re.split(r"\n(?=- )", doc)[1:]:
            if re.search(rf"(^- |[ /.;(]){re.escape(name)} \{{", e):
                return e.lstrip("- ").strip()
    return ""


class _Fixed:
    """Provider stand-in returning the host model's spec JSON, so harness.spec.specify_project validates it unchanged."""
    name = "mcp-host"

    def __init__(self, text: str):
        self.text = text

    def available(self) -> bool:
        return True

    def complete(self, messages):
        from oresme.providers.base import Completion
        return Completion(self.text, self.name)


@dataclass
class Result:
    text: str
    ok: bool = True


def _files(paths) -> str:
    ps = [str(p) for p in paths if p and Path(p).exists()]
    return ("\nfiles:\n" + "\n".join(f"  {p}" for p in ps)) if ps else ""


class Service:
    def __init__(self):
        self.sessions: dict[Path, Session] = {}
        self.active: Path | None = None

    # ---------------------------------------------------------------- projects
    def _path(self, project: str | None) -> Path:
        if project:
            p = Path(project).expanduser()
            return (p if p.is_absolute() else project_root() / p).resolve()
        if self.active:
            return self.active
        root = project_root().resolve()
        if (root / ".oresme" / "mcp_state.json").exists():
            return root
        raise SessionError("no project selected: call new_project (or open_project with a folder path) first")

    def session(self, project: str | None = None) -> Session:
        p = self._path(project)
        s = self.sessions.get(p)
        if s is None:
            s = Session.load(p)
            self.sessions[p] = s
        self.active = p
        return s

    @staticmethod
    def build_spec(request: str, discipline: str, spec: dict | None, playbook: bool):
        from oresme.app.project import electronics_spec
        from oresme.harness import playbook as pb
        from oresme.harness.cases import apply_to_spec
        from oresme.harness.intent import compile_offline
        from oresme.harness.requirements import Requirement
        from oresme.harness.spec import specify_project
        brief = compile_offline(request)
        notes: list[str] = []
        if discipline == "electronics":
            sp = electronics_spec(request)
            if spec:
                notes.append("electronics projects are free-form: behaviour is gated through `claim` + simulation; the supplied spec was not used")
        else:
            try:
                sp = specify_project(request, _Fixed(json.dumps({"requirements": [], **(spec or {})})), repair=True)
            except Exception as e:
                raise SessionError(f"spec rejected: {type(e).__name__}: {e}. Read resource oresme://spec-format for the schema.") from e
            n = apply_to_spec(sp, list(brief.cases), dict(brief.spec_fields or {}))
            if n:
                notes.append(f"{n} harness-owned requirement(s) added from matched object classes (defaults.json)")
            if not any(r.metric == "is_valid" for r in sp.requirements):
                sp.requirements.append(Requirement("R-VALID", "the model is a valid solid", "is_valid", "==", 1, "", 0))
        sp.manual_checks += [m for m in brief.manual_checks if m["text"] not in [x["text"] for x in sp.manual_checks]]
        if playbook:
            pb.attach(sp)
        return sp, brief, notes

    def new_project(self, request: str, discipline: str = "mechanical", spec: dict | None = None, project: str | None = None,
                    playbook: bool = True, replace: bool = False) -> Result:
        from oresme.agent.runner import describe, record_spec
        from oresme.app.plan import write_brief
        from oresme.app.project import ELEC_CONTEXT, save_state, slugify
        if discipline not in ("mechanical", "electronics"):
            raise SessionError("discipline must be 'mechanical' or 'electronics'")
        if not request.strip():
            raise SessionError("request is empty")
        root = project_root().resolve()
        path = self._path(project) if project else root / slugify(request, root)
        exists = (path / ".oresme" / "mcp_state.json").exists()
        if exists and not replace:
            raise SessionError(f"{path} already holds an Oresme project; open_project it, or pass replace=true to revise its spec "
                               "(the revision is recorded and shown in the report)")
        if not exists and path.exists() and ((path / "pyproject.toml").exists() or (path / ".git").exists()):
            raise SessionError(f"{path} looks like a source repository; give `project` a new sub-folder name instead")
        sp, brief, notes = self.build_spec(request, discipline, spec, playbook)
        path.mkdir(parents=True, exist_ok=True)
        if exists:
            s = self.session(str(path))
            with s.lock:
                s.revise_spec(sp, "new_project(replace=true)")
                s.meta["request"] = request
                record_spec(s.hist, sp)
                s.save()
            notes.append(f"spec REVISED (revision {len(s.meta['spec_revisions'])}); measurements kept, delivery revoked")
        else:
            s = Session(path, sp, {"request": request, "discipline": discipline, "spec_revisions": [],
                                    "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "spec_author": "host model" if spec else "harness defaults"})
            record_spec(s.hist, sp)
            s.save()
            self.sessions[path.resolve()] = s
            save_state(path, {"version": 1, "discipline": discipline, "request": request, "changes": [], "provider": "mcp",
                              "basename": path.name if discipline == "electronics" else "design", "files": {}, "runs": [], "fixtures": [],
                              "synth": list(brief.cases), "spec_fields": dict(brief.spec_fields or {})})
        write_brief(path, brief)
        self.active = path.resolve()
        text = (f"project: {path}\nBRIEF.md: {path / 'BRIEF.md'}\n" + "".join(f"note: {n}\n" for n in notes)
                + describe(sp) + ("\n\n" + ELEC_CONTEXT if discipline == "electronics" else "")
                + ("\nManual checks (not measured): " + "; ".join(m["text"] for m in sp.manual_checks) if sp.manual_checks else "")
                + "\n\nNext: " + ("concept -> " if sp.playbook.get("concept") else "")
                + ("set_circuit -> erc -> simulate -> claim -> verify" if discipline == "electronics" else "set_design -> build -> verify")
                + (" -> backer/weakest" if sp.playbook else "") + " -> finish. Only finish delivers.")
        return Result(text)

    def open_project(self, project: str) -> Result:
        return self.status(project)

    def status(self, project: str | None = None) -> Result:
        s = self.session(project)
        with s.lock:
            txt = s.box.call("status", {})
        revs = s.meta.get("spec_revisions") or []
        head = (f"project: {s.project} ({s.spec.discipline}; delivered: {s.st.delivered})\nrequest: {s.meta.get('request', '')}\n"
                f"design hash: {s.st.design_hash()}  builds: {s.st.build_n}" + (f"\nspec revisions: {len(revs)}" if revs else "") + "\n")
        return Result(head + txt + _files([s.st.step, s.project / "REPORT.md"]))

    # ---------------------------------------------------------------- tools
    def call(self, name: str, args: dict, project: str | None = None) -> Result:
        if name in EXCLUDED_TOOLS:
            raise SessionError(f"{name} is not callable through call()")
        s = self.session(project)
        if not hasattr(s.box, f"t_{name}"):
            raise SessionError(f"tool {name!r} does not apply to a {s.spec.discipline} project")
        with s.lock:
            out = s.box.call(name, {k: v for k, v in args.items() if v is not None})
            s.save()
        extra = []
        if name in ("build", "verify") and s.st.step:
            extra = [s.st.step, Path(s.st.step).parent]
        if name == "layout":
            extra = sorted(s.work.glob("**/*.kicad_pcb"))[-1:]
        return Result(out[:MAX_TEXT] + _files(extra), not out.startswith("error"))

    def finish(self, project: str | None = None) -> Result:
        """The real gate. Refuses (ok=False) with the failing gates until they pass; then writes REPORT.md and installs the native files."""
        from oresme.agent.report import write_delivery
        from oresme.agent.runner import AgentResult
        from oresme.app.project import hashes, install, load_state, save_state
        s = self.session(project)
        with s.lock:
            verdict = s.box.call("finish", {})
            if not s.st.delivered:
                s.save()
                return Result("REFUSED: delivery blocked by the harness gate. Fix the design and re-measure, then call finish again.\n" + verdict, False)
            report = write_delivery(s.st, s.st.build_n)
            if not s.st.delivered:      # the report's own gate disagreed (e.g. stale artifacts): still refuse
                s.save()
                return Result("REFUSED: the delivery report did not confirm the gate.\n" + report.read_text()[:MAX_TEXT], False)
            app = load_state(s.project)
            install(s.project, AgentResult(True, s.st.build_n, s.st, report), app, lambda m: None, s.spec)
            rep = s.project / "REPORT.md"
            rep.write_text(rep.read_text() + self._provenance(s))
            app["files"] = hashes(s.project, app)
            app.setdefault("runs", []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "mcp", "delivered": True,
                                               "steps": s.st.build_n, "directory": s.work.name})
            save_state(s.project, app)
            s.save()
        files = sorted(p for p in s.project.iterdir() if p.is_file() and not p.name.startswith("."))
        return Result(verdict[:MAX_TEXT] + f"\n\nDelivered to {s.project}. Report: {rep}" + _files(files))

    @staticmethod
    def _provenance(s: Session) -> str:
        revs = s.meta.get("spec_revisions") or []
        out = ("\n## Spec provenance (MCP)\n\n"
               f"- Driven through the Oresme MCP server by an external host model. Requirements authored by: {s.meta.get('spec_author', 'unknown')}; "
               "harness defaults and gates were added and enforced server-side.\n"
               "- Every measurement above was produced by an Oresme tool and checked by the server-side finish gate.\n")
        if revs:
            out += f"- The spec was revised {len(revs)} time(s) after creation:\n" + "".join(
                f"  - {r['t']}: removed {r['removed'] or '-'}, changed {r['changed'] or '-'}, added {r['added'] or '-'}\n" for r in revs)
        return out

    def render(self, project: str | None = None) -> Result:
        """Studio PNG renders of the current build (pyvista in a child process; matplotlib fallback) for visual review."""
        s = self.session(project)
        if s.spec.discipline == "electronics":
            pics = sorted([*s.work.glob("**/*.png"), *s.work.glob("**/*.svg")], key=lambda p: p.stat().st_mtime)[-6:]
            return Result("PCB renders (from layout):" + _files(pics) if pics else "no board renders yet; run layout first", bool(pics))
        if not s.st.step or not Path(s.st.step).exists():
            return Result("nothing to render: run build first", False)
        if s.st.built_hash != s.st.design_hash():
            return Result("the last build is stale (design changed since); run build first", False)
        out = s.work / "renders" / s.st.built_hash
        out.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([sys.executable, "-m", "oresme.mcp.render", str(s.st.step), str(out / "preview")],
                           capture_output=True, text=True, timeout=400, stdin=subprocess.DEVNULL)
        pics = sorted(out.glob("*.png"))
        if not pics:
            return Result("render failed: " + (r.stderr or r.stdout or "no output")[-400:], False)
        return Result(f"renders of build {s.st.built_hash} (open the PNGs to review the geometry):" + _files(pics))
