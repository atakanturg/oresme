from __future__ import annotations

import argparse
import sys
from pathlib import Path



def lab_main(argv: list[str]) -> int:
    from oresme.providers import get_provider
    from oresme.lab import pipeline, report
    ap = argparse.ArgumentParser(prog="oresme lab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("task"); b.add_argument("--provider", default="claude-code")
    b.add_argument("--model"); b.add_argument("--timeout", type=float); b.add_argument("--label", default="run"); b.add_argument("--max-steps", type=int, default=30)
    rw = sub.add_parser("raw"); rw.add_argument("task"); rw.add_argument("--provider", default="claude-code"); rw.add_argument("--model"); rw.add_argument("--timeout", type=float); rw.add_argument("--label", default="raw")
    c = sub.add_parser("compare"); c.add_argument("task"); c.add_argument("run_id")
    sub.add_parser("report")
    v = sub.add_parser("variant"); v.add_argument("kind", choices=["ladder", "twin", "tighten"]); v.add_argument("task")
    v.add_argument("--suffix"); v.add_argument("--set", nargs="*", default=[], help="REQID=TARGET ...")
    v.add_argument("--fraction", type=float, default=0.7)
    a = ap.parse_args(argv)
    if a.cmd == "report":
        print(report.render(pipeline.LAB)); return 0
    if a.cmd == "variant":
        from oresme.lab import variants
        if a.kind == "tighten":
            print(variants.tighten(a.task, a.suffix, {k: float(v) for k, v in (x.split("=") for x in a.set)})); return 0
        print(variants.ladder(a.task, a.fraction) if a.kind == "ladder" else variants.twin(a.task)); return 0
    task = pipeline.load_task(a.task)
    if a.cmd == "raw":
        kw = {"model": a.model} if a.model else {}
        if a.timeout:
            kw["timeout"] = a.timeout
        if a.provider in ("claude-code", "codex"):
            kw["isolated"] = True
        rec = pipeline.raw_build(task, get_provider(a.provider, **kw), a.label)
        print(f"run {rec['run_id']} delivered={rec['delivered']} contaminated={rec['contaminated']}"); return 0
    if a.cmd == "build":
        kw = {"model": a.model} if a.model else {}
        if a.timeout:
            kw["timeout"] = a.timeout
        if a.provider in ("claude-code", "codex"):
            kw["isolated"] = True   # blind protocol: claude = tool-less; codex = empty cwd + audited commands
        rec = pipeline.blind_build(task, get_provider(a.provider, **kw), a.label, max_steps=a.max_steps,
                                   on_event=lambda m: print("  " + m, flush=True))
        print(f"run {rec['run_id']} delivered={rec['delivered']} contaminated={rec['contaminated']}")
        return 0
    rec = pipeline.compare_run(task, a.run_id)
    print(rec["comparison"]["verdict"]); return 0


APP_COMMANDS = {"export", "gallery", "print", "setup", "doctor", "new", "edit", "open", "list", "ui", "testplan",
                "coach", "plan", "review"}


ROOT_HELP = """usage: oresme <command> [options]

Start and design:
  setup [--provider NAME] [--model NAME] [--projects-dir DIR]  connect an existing AI
  new <request> [options]                                     design and validate a project
  plan <request> [--mode ask|auto]                            write a design brief without building
  coach <request> [options]                                   refine a request into a brief and prompt
  edit <project> <change> [options]                           revise an existing project

Inspect and validate:
  doctor                                                      check required tools
  review <project> [--critique]                               write a design review
  testplan <project>                                          show physical tests still to run
  list                                                        list projects
  open <project>                                              open project files in their native app

Export and deliver:
  export <project> [--out DIR]                                write neutral engineering formats
  print <project>                                             analyze orientation and prepare print files
  gallery [--out DIR]                                        build a gallery of local projects
  gallery build <registry-dir> [--out DIR]                    build a gallery from a design registry

Advanced and research:
  ui [--port N] [--no-open]                                   launch the local web app
  mcp [--root DIR]                                            run the MCP server (Claude Code, Codex, Cursor)
  setup claude|codex [--apply]                                print or apply the MCP host registration
  registry validate|build <dir> [--out DIR]                   check a registry or build its gallery
  bundle <project> --out DIR | bundle verify <dir>            assemble or check a delivery bundle
  lab build|raw|compare|report|variant ...                     run the engineering evaluation lab
  --version                                                   print the installed version

Compatibility:
  oresme \"<objective>\" [--provider NAME --model NAME --project DIR --max-steps N]
  With a configured account, a bare request is shorthand for `oresme new`. Supplying
  `--project` keeps the legacy direct workflow. Run `oresme <command> --help` for options.
"""


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except ModuleNotFoundError as e:      # bare install without the `cad` extra: say what to install instead of a traceback
        if e.name and e.name.split(".")[0] in ("numpy", "scipy", "sympy", "build123d", "trimesh", "PIL", "gmsh", "skfem", "pint", "mujoco", "pyspice", "PySpice"):
            print(f"oresme: missing optional dependency '{e.name}'. Install the engineering extras:  pip install \"oresme[cad]\"  "
                  f"(uv: uv tool install --force \"oresme[cad]\"; or re-run scripts/install.sh with ORESME_EXTRAS=cad). `oresme doctor` lists what is missing.", file=sys.stderr)
            return 2
        raise


def _main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    if argv in (['--help'], ['-h']):
        print(ROOT_HELP, end="")
        return 0
    if argv[:1] in (["--version"], ["-V"], ["version"]):
        from oresme import __version__
        print(f"oresme {__version__}")
        return 0
    if argv[:1] == ["bundle"]:
        from oresme.bundle import main as bundle_main
        return bundle_main(argv[1:])
    if argv[:1] == ["lab"]:
        return lab_main(argv[1:])
    if argv[:1] == ["registry"]:
        from oresme.registry import main as reg_main
        return reg_main(argv[1:])
    if argv[:1] == ["mcp"]:                  # stdio MCP server for Claude Code / Codex / other MCP hosts (extra: oresme[mcp])
        try:
            from oresme.mcp.server import main as mcp_main
        except ModuleNotFoundError as e:
            if e.name and e.name.split(".")[0] in ("mcp", "anyio", "pydantic"):
                print('oresme mcp needs the MCP extra:  pip install "oresme[mcp]"  (uv: uv tool install --force "oresme[mcp,cad]")', file=sys.stderr)
                return 2
            raise
        return mcp_main(argv[1:])
    if argv[:1] == ["doctor"]:               # light path: must work on a bare `pip install oresme` (no numpy/build123d)
        from oresme.app.doctor import run_doctor
        return run_doctor()
    if argv[:2] == ["gallery", "build"]:
        from oresme.registry import main as reg_main
        rest = argv[2:]
        return reg_main(["build", *rest])
    from oresme.app import cli as app_cli
    if argv[:1] and argv[0] in APP_COMMANDS:
        return app_cli.main(argv)
    if argv and not argv[0].startswith("-") and "--project" not in argv:
        from oresme.app import config
        if config.exists():                       # configured: a bare request means `oresme new "<request>"`
            return app_cli.main(["new"] + argv)
    if not argv:
        print("usage: oresme setup | doctor | new \"<request>\" | edit <project> \"<change>\" | open <project> | list")
        return 0
    return legacy_main(argv)


def legacy_main(argv: list[str]) -> int:
    from oresme.agent.runner import run_agent
    from oresme.harness.spec import specify_project
    from oresme.providers import get_provider, provider_names
    p = argparse.ArgumentParser(prog="oresme")
    p.add_argument("objective")
    p.add_argument("--provider", default="claude-code", choices=provider_names())
    p.add_argument("--model")
    p.add_argument("--project", default="./project", type=Path)
    p.add_argument("--max-steps", type=int, default=25)
    a = p.parse_args(argv)

    kwargs = {"model": a.model} if a.model else {}
    prov = get_provider(a.provider, **kwargs)
    if not prov.available():
        print(f"provider {a.provider} is not available", file=sys.stderr)
        return 2
    spec = specify_project(a.objective, prov)
    print(f"Material: {spec.material}   Frame: {spec.frame_note}")
    print("Requirements:")
    for r in spec.requirements:
        print(f"  {r.id}: {r.text}  [{r.metric} {r.comparator} {r.target}]")
    for c in spec.load_cases:
        print(f"  load case {c.id}: {c.description}")
    res = run_agent(spec, prov, a.project, a.max_steps, on_event=lambda m: print("  " + m, flush=True))
    print(f"\n{'VERIFIED' if res.delivered else 'NOT VERIFIED'} after {res.steps} steps. Report: {res.report_path}")
    return 0 if res.delivered else 1


if __name__ == "__main__":
    raise SystemExit(main())
