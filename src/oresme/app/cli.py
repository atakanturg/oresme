from __future__ import annotations

import argparse
import os
import sys

from oresme.providers import get_provider
from oresme.providers.base import ProviderError

from . import config, project
from .doctor import run_doctor
from .setup import run_setup


def _provider(a):
    cfg = config.load()
    name = getattr(a, "provider", None) or cfg["provider"]
    if not name:
        raise project.AppError("no provider configured; run `oresme setup` first")
    name = {"claude": "claude-code"}.get(name, name)
    model = getattr(a, "model", None) or cfg["model"]
    try:
        prov = get_provider(name, **({"model": model} if model else {}))
    except ProviderError as e:
        raise project.AppError(str(e)) from e
    if not prov.available():
        raise project.AppError(f"provider {name} is not available; run `oresme doctor`")
    return prov, name


def _report(o, verb: str) -> int:
    print(f"\n{verb} {o.project}")
    print(o.summary)
    print(f"Opened: {o.opened}" if o.opened else "Not opened in an app (use `oresme open <project>`).")
    return 0 if o.result.delivered else 1


def _coach(a, cfg) -> int:
    import json as _json
    from pathlib import Path

    from oresme.harness.coach import plan_questions, run_coach
    from oresme.harness.intent import render_brief
    answers = _json.loads(Path(a.answers).read_text()) if a.answers else {}
    ask = input if (sys.stdin.isatty() and not a.defaults and not a.answers and not a.json) else None
    if ask is None and not a.defaults and not a.answers:   # nobody to answer: just show the ranked questions
        qs = plan_questions(a.request, a.max_questions)
        if a.json:
            print(_json.dumps([q.to_dict() for q in qs], indent=1))
        else:
            for n, q in enumerate(qs, 1):
                print(f"{n}. {q.question}\n   why: {q.why}\n   trade-off: {q.tradeoff}\n   default: {q.default}")
            from oresme.harness.coach import scope_limits
            for n in scope_limits(a.request):
                print(f"SCOPE LIMIT: {n}")
            print("\n(re-run with --defaults or --answers FILE to build the brief)" if qs else "No questions: the request already covers the high-value topics.")
        return 0
    prov = _provider(a)[0] if a.rephrase else None
    r = run_coach(a.request, answers, a.defaults, ask, prov, a.max_questions)
    if a.json:
        print(_json.dumps(r.to_dict(), indent=1))
    else:
        print(render_brief(r.brief))
        for n in r.scope_notes:
            print(f"SCOPE LIMIT: {n}")
        print(f"Ideal prompt (reuse this):\n  {r.ideal_prompt}\n\nprompt quality: {r.quality_before['score']} -> {r.quality_after['score']}")
        for s in r.quality_before["top_improvements"]:
            print(f"  - {s}")
    if a.out:
        out = Path(a.out).expanduser(); out.mkdir(parents=True, exist_ok=True)
        (out / "BRIEF.md").write_text(render_brief(r.brief)); (out / "brief.json").write_text(_json.dumps(r.brief.to_dict(), indent=2))
        (out / "IDEAL_PROMPT.txt").write_text(r.ideal_prompt + "\n")
        print(f"wrote {out}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="oresme")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="link your existing AI and save preferences")
    s.add_argument("host", nargs="?", choices=("claude", "codex"), help="print (or with --apply, run) the MCP registration for Claude Code or Codex")
    s.add_argument("--apply", action="store_true", help="with claude|codex: register the MCP server through the host CLI (idempotent)")
    s.add_argument("--scope", choices=("user", "project", "local"), default="user", help="with claude: Claude Code MCP scope (default user)")
    s.add_argument("--provider"); s.add_argument("--model"); s.add_argument("--projects-dir")
    sub.add_parser("doctor", help="check required tools")
    for name in ("new", "edit"):
        n = sub.add_parser(name)
        if name == "edit":
            n.add_argument("project")
            n.add_argument("change")
        else:
            n.add_argument("request")
            n.add_argument("--discipline", choices=project.DISCIPLINES)
            n.add_argument("--plan", choices=("ask", "auto", "off"), help="intent preflight: brief + assumptions (default: auto for short/number-free prompts)")
            n.add_argument("--decompose", action="store_true", help="force: one project per subsystem + integration spec + SYSTEM.md (automatic when the brief has subsystems of different disciplines or a mount/clearance interface)")
            n.add_argument("--max-subsystems", type=int, default=5, help="cap on decomposed subsystems (default 5; electronics always merged into one)")
            n.add_argument("--no-decompose", action="store_true", help="build the whole brief as ONE part even when it has several subsystems")
            n.add_argument("--variants", type=int, default=0, help="build up to N materially different concepts and compare measured metrics")
            n.add_argument("--coach", action=argparse.BooleanOptionalAction, default=None, help="ask up to 5 high-value questions first and build from the refined prompt (default: on at an interactive terminal, off otherwise)")
            n.add_argument("--fit", help="existing project whose routed PCB the new part must fit around (e.g. an enclosure)")
        n.add_argument("--provider"); n.add_argument("--model"); n.add_argument("--max-steps", type=int, default=25)
        n.add_argument("--no-open", action="store_true")
        n.add_argument("--sandbox", choices=("none", "docker"), default=None, help="run agent-authored CAD code in a scrubbed-env subprocess (none) or a locked-down container (docker; needs image oresme:local)")
    co = sub.add_parser("coach", help="adaptive interview (<=5 questions) -> complete BRIEF.md + a reusable ideal prompt; no building")
    co.add_argument("request"); co.add_argument("--answers", help="JSON file {topic-or-question: answer}; unanswered questions use defaults")
    co.add_argument("--defaults", action="store_true", help="accept every default without asking"); co.add_argument("--json", action="store_true")
    co.add_argument("--max-questions", type=int, default=5); co.add_argument("--out", help="directory for BRIEF.md, brief.json and IDEAL_PROMPT.txt")
    co.add_argument("--rephrase", action="store_true", help="let the configured AI re-word the questions (selection/ranking stay deterministic)")
    co.add_argument("--provider"); co.add_argument("--model")
    pl = sub.add_parser("plan", help="write BRIEF.md (requirements with provenance, assumptions, <=3 questions) without building")
    pl.add_argument("request"); pl.add_argument("--mode", choices=("ask", "auto"), default="auto"); pl.add_argument("--provider"); pl.add_argument("--model")
    rv = sub.add_parser("review", help="design review: checklist + follow-up prompts -> REVIEW.md")
    rv.add_argument("project"); rv.add_argument("--critique", action="store_true", help="add one LLM critique call (proposals only)")
    rv.add_argument("--provider"); rv.add_argument("--model")
    tp = sub.add_parser("testplan", help="print the project's TEST_PLAN.md (bench tests for everything software cannot settle; written on every delivery)")
    tp.add_argument("project")
    o = sub.add_parser("open"); o.add_argument("project")
    sub.add_parser("list")
    g = sub.add_parser("gallery", help="build a browsable HTML gallery of all projects; `gallery build <registry-dir> [--out D]` builds from a design registry"); g.add_argument("--out"); g.add_argument("rest", nargs="*")
    e = sub.add_parser("export", help="write STEP/IGES/STL/3MF/DXF or KiCad/netlist/PDF/BOM for other programs")
    e.add_argument("project"); e.add_argument("--out")
    pr = sub.add_parser("print", help="3D-print analysis: orientation search, real slice (if a slicer is installed), PRINT.md")
    pr.add_argument("project"); pr.add_argument("--layer-height", type=float, default=0.2); pr.add_argument("--infill", type=float, default=0.15)
    u = sub.add_parser("ui", help="open the local web app (127.0.0.1 only)")
    u.add_argument("--port", type=int, default=0); u.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    if getattr(a, "sandbox", None):
        os.environ["ORESME_SANDBOX"] = a.sandbox
    try:
        if a.cmd == "setup" and a.host:
            from .hosts import run_host_setup
            return run_host_setup(a.host, a.apply, a.scope)
        if a.cmd == "setup":
            return run_setup(a.provider, a.model, a.projects_dir)
        if a.cmd == "doctor":
            return run_doctor()
        if a.cmd == "ui":
            from .server import serve
            return serve(a.port, not a.no_open)
        if a.cmd == "gallery" and a.rest[:1] == ["build"]:
            from oresme.registry import main as reg_main
            return reg_main(["build", *a.rest[1:]] + (["--out", a.out] if a.out else []))
        cfg = config.load()
        if a.cmd == "coach":
            return _coach(a, cfg)
        if a.cmd == "list":
            rows = project.list_projects(config.projects_dir(cfg))
            for r in rows:
                flag = {True: "verified", False: "NOT verified", None: "?"}[r["delivered"]]
                print(f"{r['name']:32} {r['discipline']:12} {flag:13} {r['when']}  {r['request'][:50]}")
            if not rows:
                print(f"no projects in {config.projects_dir(cfg)}")
            return 0
        if a.cmd == "open":
            d = project.resolve(a.project, cfg)
            cmd = project.open_in_app(d, project.load_state(d))
            print(f"opened: {cmd}" if cmd else f"nothing to open (or not macOS); files are in {d}")
            return 0
        if a.cmd == "gallery":
            import subprocess
            from pathlib import Path

            from .gallery import build_gallery
            show = Path("~/Oresme-showcase").expanduser()
            idx = build_gallery(config.projects_dir(cfg), Path(a.out or "~/Oresme-gallery").expanduser(), [show] if show.exists() else [])
            print(f"gallery: {idx}")
            subprocess.run(["open", str(idx)], capture_output=True) if sys.platform == "darwin" else None
            return 0
        if a.cmd == "print":
            from oresme.tools.print3d import export_print
            d = project.resolve(a.project, cfg)
            step = next(iter([p for p in (d / "design.step",) if p.exists()]), None)
            if step is None:
                raise project.AppError("no design.step in the project; build the part first")
            r = export_print(d, d / "print", step, a.layer_height, a.infill)
            if not r["details"]:
                print("not a printable-polymer project (metal/CNC material): nothing to do")
                return 0
            (d / "PRINT.md").write_text((d / "print" / "PRINT.md").read_text())
            b, sl = r["details"]["orientation"], r["details"]["slice"] or {}
            print(f"orientation: {b['label']}  support {b['support_fraction']*100:.1f}%  bed {b['bed_contact_mm2']:.0f} mm2  bridge {b['longest_bridge_mm']:.1f} mm")
            s = sl.get("stats")
            print(f"sliced (PrusaSlicer): {s['time_min']:.0f} min, {s['filament_g']:.1f} g, {s['layers']} layers" if s else "no slicer: estimates only (assumed)")
            for w in r["details"]["warnings"]:
                print("WARNING:", w)
            print(f"wrote {d / 'PRINT.md'} and {', '.join(r['files'])} in {d / 'print'}")
            return 0
        if a.cmd == "export":
            from pathlib import Path

            from oresme.export import export_project
            d = project.resolve(a.project, cfg)
            r = export_project(d, Path(a.out) if a.out else None)
            bad = {k: v for k, v in r["files"].items() if not isinstance(v, str)}
            print(f"exported {len(r['files']) - len(bad)} formats to {r['dir']}" + (f"; failed: {', '.join(bad)}" if bad else ""))
            return 1 if bad else 0
        if a.cmd == "testplan":
            d = project.resolve(a.project, cfg)
            f = d / "TEST_PLAN.md"
            print(f.read_text() if f.exists() else f"no TEST_PLAN.md in {d}; it is written when a design is delivered")
            return 0 if f.exists() else 1
        if a.cmd == "review" and not a.critique:
            from oresme.harness.review import review_project
            d = project.resolve(a.project, cfg)
            r = review_project(d)
            (d / "REVIEW.md").write_text(r.markdown())
            print(r.markdown() + f"wrote {d / 'REVIEW.md'}")
            return 0
        edit_project = project.resolve(a.project, cfg) if a.cmd == "edit" else None
        prov, pname = _provider(a)
        ask = input if sys.stdin.isatty() else None
        if a.cmd == "plan":
            from . import plan as planner
            out = planner.plan_only(a.request, prov, config.projects_dir(cfg), a.mode, ask, lambda m: print(m, flush=True))
            print(out.read_text() + f"wrote {out}")
            return 0
        if a.cmd == "review":
            from oresme.harness.review import review_project
            d = project.resolve(a.project, cfg)
            r = review_project(d, prov)
            (d / "REVIEW.md").write_text(r.markdown())
            print(r.markdown() + f"wrote {d / 'REVIEW.md'}")
            return 0
        if a.cmd == "new":
            from . import plan as planner
            mode = a.plan or planner.default_mode(a.request)
            say = lambda m: print(m, flush=True)   # noqa: E731
            if a.decompose or a.variants:
                brief = planner.plan(a.request, prov, "ask" if mode == "ask" else "auto", ask, say)
                planner.apply_coach_defaults(brief, a.request, ask, say)
                parent = config.projects_dir(cfg)
                if a.variants:
                    print(f"wrote {planner.variants(brief, prov, parent, a.variants, say, max_steps=a.max_steps, no_open=True, provider_name=pname) / 'VARIANTS.md'}")
                else:
                    made = planner.decompose(brief, prov, parent, say, max_subsystems=a.max_subsystems, max_steps=a.max_steps, no_open=a.no_open, provider_name=pname)
                    print("created: " + ", ".join(str(m) for m in made))
                return 0
            brief = None
            coach_on = a.coach if a.coach is not None else (sys.stdin.isatty() and not a.fit)
            if coach_on:
                from oresme.harness.coach import run_coach
                say("Quick questions first (Enter accepts the suggested default):")
                cr = run_coach(a.request, ask=ask, provider=prov)
                say(f"Refined prompt (reuse it next time):\n  {cr.ideal_prompt}\nprompt quality {cr.quality_before['score']} -> {cr.quality_after['score']}")
                a.request, brief, mode = cr.ideal_prompt, cr.brief, "off"
            if mode != "off" and not a.fit:
                brief = planner.plan(a.request, prov, "ask" if mode == "ask" else "auto", ask, say)
                if not a.no_decompose and planner.should_decompose(brief):
                    planner.apply_coach_defaults(brief, a.request, ask, say)
                if not a.no_decompose and planner.should_decompose(brief):
                    say("brief has several subsystems (different disciplines or a mount/clearance interface): building them separately (use --no-decompose for one part)")
                    made = planner.decompose(brief, prov, config.projects_dir(cfg), say, max_subsystems=a.max_subsystems, max_steps=a.max_steps, no_open=a.no_open, provider_name=pname)
                    print("created: " + ", ".join(str(m) for m in made))
                    return 0
            print("Working on it (this can take several minutes)...")
            o = project.create(a.request, prov, config.projects_dir(cfg), a.discipline, a.max_steps, ask,
                               lambda m: print(m, flush=True), a.no_open, provider_name=pname,
                               fit=project.resolve(a.fit, cfg) if a.fit else None, plan=mode, brief=brief)
            return _report(o, "Created")
        d = edit_project
        o = project.edit(d, a.change, prov, a.max_steps, lambda m: print(m, flush=True), a.no_open)
        return _report(o, "Updated")
    except project.AppError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
