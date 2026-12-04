"""`oresme mcp`: stdio MCP server exposing Oresme's deterministic engineering tools to a host agent (Claude Code, Codex, Cursor, ...).

Tools are generated from the existing tool boxes (agent/tools.Toolbox, agent/etools.ElecBox): same names, same arguments, same
documentation, same code path (`BaseBox.call`). The server adds project selection (`project` argument), persistence, `render`,
and a `finish` that runs the real gate server-side. Long runs (CAD, meshing, FEA, SPICE) already run in subprocesses; each call
also runs off the event loop in a worker thread.

Requires the optional extra: pip install "oresme[mcp]"   (Python MCP SDK v2, `mcp.server.mcpserver.MCPServer`)."""
from __future__ import annotations

import inspect
import typing
from functools import partial
from pathlib import Path
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from oresme import __version__, knowledge_dir

from .core import Result, Service, box_tools, tool_doc
from .session import SessionError

PLAYBOOK = Path(__file__).with_name("playbook.md")

INSTRUCTIONS = """Oresme: deterministic engineering harness (CAD/FEA, electronics/PCB, 3D printing, robotics).
You design; Oresme measures. Workflow: new_project (request + spec) -> concept (if playbook) -> set_design/set_circuit -> build/simulate
-> verify -> backer/weakest -> finish. Measurements come only from these tools and are stamped with the design hash; you can never write a
measured value. `finish` runs the delivery gate on the server and refuses, listing the failing gates, until they pass. Never call a design
verified unless finish returned VERIFIED. Read resource oresme://playbook for the full method and oresme://spec-format for the spec schema."""

PROJECT_DOC = ("project: project folder (absolute, or relative to the session directory). Omit to use the project selected by the last "
               "new_project/open_project call.")


def _run(fn, *a, **kw) -> str:
    try:
        r: Result = fn(*a, **kw)
    except SessionError as e:
        raise ToolError(str(e)) from e
    if not r.ok:
        raise ToolError(r.text)
    return r.text


def _make_box_tool(svc: Service, name: str, cls) -> Any:
    method = getattr(cls, f"t_{name}")
    try:
        hints = typing.get_type_hints(method)
    except Exception:  # noqa: BLE001 - unresolved annotation: fall back to Any
        hints = {}
    params, var_kw = [], False
    for p in inspect.signature(method).parameters.values():
        if p.name == "self":
            continue
        if p.kind is inspect.Parameter.VAR_KEYWORD:
            var_kw = True
            continue
        ann = hints.get(p.name, Any)
        params.append(inspect.Parameter(p.name, inspect.Parameter.KEYWORD_ONLY, default=p.default, annotation=ann))
    if var_kw:
        params.append(inspect.Parameter("options", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=dict | None))
    params.append(inspect.Parameter("project", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None))
    arg_names = [p.name for p in params]

    async def tool(**kw):
        project = kw.pop("project", None)
        opts = kw.pop("options", None) or {}
        args = {k: v for k, v in kw.items() if k in arg_names}
        args.update(opts)
        return await anyio.to_thread.run_sync(partial(_run, svc.call, name, args, project))

    tool.__signature__ = inspect.Signature(params, return_annotation=str)
    tool.__annotations__ = {p.name: p.annotation for p in params} | {"return": str}
    tool.__name__ = name
    return tool


def build_server(svc: Service | None = None) -> MCPServer:
    svc = svc or Service()
    mcp = MCPServer("oresme", instructions=INSTRUCTIONS, version=__version__)

    # ---------------------------------------------------------------- project tools
    async def new_project(request: str, discipline: str = "mechanical", spec: dict | None = None, project: str | None = None,
                          playbook: bool = True, replace: bool = False) -> str:
        return await anyio.to_thread.run_sync(partial(_run, svc.new_project, request, discipline, spec, project, playbook, replace))

    mcp.add_tool(new_project, description=(
        "Create an Oresme project folder (BRIEF.md, harness-owned spec, empty measurement ledger) and select it.\n"
        "request: the user's request in plain words. discipline: mechanical | electronics.\n"
        "spec (mechanical): JSON object in the schema of resource oresme://spec-format: material, requirements [{id,text,metric,comparator,target,"
        "tolerance}], load_cases, modal/thermal/motion/machine/actuator/pose/frame cases, fits, stacks, manual_checks. Unmeasurable requirements are moved "
        "to manual checks; harness defaults for matched object classes are added. Electronics projects are free-form (use claim after simulate).\n"
        "playbook (default true): enforce concept matrix, hand-calc backers and weakest-link refinement at finish.\n"
        "project: folder to use (default: a new sub-folder of the session directory named after the request).\n"
        "replace: revise the spec of an existing project (recorded in the report; measurements kept, delivery revoked)."))

    async def open_project(project: str) -> str:
        return await anyio.to_thread.run_sync(partial(_run, svc.open_project, project))

    mcp.add_tool(open_project, description="Select an existing Oresme MCP project folder and show its status. " + PROJECT_DOC)

    async def status(project: str | None = None) -> str:
        return await anyio.to_thread.run_sync(partial(_run, svc.status, project))

    mcp.add_tool(status, description="Requirements, current measurements (with evidence class), stale measurements and file paths. " + PROJECT_DOC)

    async def finish(project: str | None = None) -> str:
        return await anyio.to_thread.run_sync(partial(_run, svc.finish, project))

    mcp.add_tool(finish, description=(
        "Ask the harness to verify and deliver. The gate runs on the server: every requirement must be met by a current-design measurement "
        "from an Oresme tool (plus hard process rules, playbook artifacts and the appearance gate). If anything fails, the call is REFUSED "
        "with the failing gates and nothing is delivered. On success writes REPORT.md, TEST_PLAN.md and the native design files into the "
        "project folder. " + PROJECT_DOC))

    async def render(project: str | None = None) -> str:
        return await anyio.to_thread.run_sync(partial(_run, svc.render, project))

    mcp.add_tool(render, description=("Render PNG views (iso, side, cutaway, exploded for assemblies) of the current build and return their "
                                      "paths for visual review; electronics: board renders from layout. Viewing aid only, never a measurement. " + PROJECT_DOC))

    # ---------------------------------------------------------------- engineering tools (generated from the tool boxes)
    for name, classes in sorted(box_tools().items()):
        if name == "status":
            continue
        doc = tool_doc(name) or (getattr(classes[0], f"t_{name}").__doc__ or "").strip() or f"Oresme tool {name}."
        only = "" if len(classes) == 2 else (" [mechanical projects only]" if classes[0].__name__ == "Toolbox" else " [electronics projects only]")
        mcp.add_tool(_make_box_tool(svc, name, classes[0]), name=name, description=doc + only + "\n" + PROJECT_DOC)

    # ---------------------------------------------------------------- resources
    @mcp.resource("oresme://playbook", name="playbook", description="Oresme engineering playbook (concept matrix, backers, weakest link, evidence, finish)",
                  mime_type="text/markdown")
    def playbook_resource() -> str:
        return PLAYBOOK.read_text()

    @mcp.resource("oresme://spec-format", name="spec-format", description="JSON schema and rules for the `spec` argument of new_project, with every measurable metric",
                  mime_type="text/plain")
    def spec_format() -> str:
        from oresme.harness.spec import PROJECT_PROMPT
        return PROJECT_PROMPT

    @mcp.resource("oresme://tools", name="tool-guide", description="Full guide to the mechanical and electronics tools", mime_type="text/plain")
    def tool_guide() -> str:
        from oresme.agent import etools, tools
        return "MECHANICAL\n" + tools.DOC + "\n\nELECTRONICS\n" + etools.DOC

    def _reader(f: Path):
        def read() -> str:
            return f.read_text()
        return read

    for f in sorted(knowledge_dir().glob("*.md")):
        mcp.resource(f"oresme://knowledge/{f.stem}", name=f"knowledge-{f.stem}", description=f"Oresme knowledge pack: {f.stem}",
                     mime_type="text/markdown")(_reader(f))

    # ---------------------------------------------------------------- prompts
    @mcp.prompt(name="design", description="Design a part or circuit with Oresme, following the playbook and ending with finish")
    def design_prompt(request: str) -> str:
        return (PLAYBOOK.read_text() + "\n\n---\nUser request:\n" + request +
                "\n\nStart by restating the requirements as numbers, read oresme://spec-format, then call new_project.")

    @mcp.prompt(name="review", description="Review an Oresme project's evidence honestly")
    def review_prompt(project: str = "") -> str:
        return (f"Call status{' for project ' + project if project else ''}. For every requirement give the measured value, its evidence class "
                "and margin; list stale or unmeasured items, manual checks and physical tests still needed. Do not claim anything the ledger "
                "does not show. If not delivered, say exactly which gates fail and what to change.")

    return mcp


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os
    ap = argparse.ArgumentParser(prog="oresme mcp", description="Run the Oresme MCP server on stdio (for Claude Code, Codex, Cursor, ...)")
    ap.add_argument("--root", help="directory for new and relative project paths (default: $CLAUDE_PROJECT_DIR or the current directory)")
    a = ap.parse_args(argv)
    if a.root:
        os.environ["ORESME_MCP_ROOT"] = a.root
    build_server().run("stdio")
    return 0
