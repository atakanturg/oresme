from __future__ import annotations

import sys
from typing import Callable

from . import config
from .detect import ProviderInfo, detect_all


def run_setup(provider: str | None = None, model: str | None = None, projects_dir: str | None = None,
              interactive: bool | None = None, ask: Callable[[str], str] = input,
              detect: Callable[[], list[ProviderInfo]] = detect_all, out=print) -> int:
    interactive = sys.stdin.isatty() if interactive is None else interactive
    infos = detect()
    out("Looking for AI tools you already use (Oresme never touches your credentials):")
    for i in infos:
        state = "not found" if not i.found else {"ok": "ready", "no": "found, NOT signed in", "unknown": "found"}[i.auth]
        extra = f"  models: {', '.join(i.models[:5])}" if i.models else ""
        out(f"  {i.name:12} {state}{extra}" + (f"   -> {i.note}" if i.note else ""))
    usable = [i for i in infos if i.usable]
    by_name = {i.name: i for i in infos}
    cfg = config.load()

    if provider:
        provider = {"claude": "claude-code"}.get(provider, provider)
        if provider not in by_name:
            out(f"Unknown provider {provider!r}. Choose from: {', '.join(by_name)}")
            return 2
        if not by_name[provider].usable:
            out(f"{provider} is not usable yet: {by_name[provider].note or 'not found'}")
            return 2
        chosen = by_name[provider]
    elif not usable:
        out("\nNo usable AI found. Install and sign in to one of: Claude Code, Codex CLI, or run Ollama locally, then re-run `oresme setup`.")
        return 2
    elif len(usable) == 1 or not interactive:
        chosen = usable[0]
        if len(usable) > 1:
            out(f"\nMultiple providers available; defaulting to {chosen.name}. Use --provider to choose.")
    else:
        out("\nWhich should Oresme use by default?")
        for n, i in enumerate(usable, 1):
            out(f"  {n}) {i.name}")
        while True:
            a = ask(f"Choose 1-{len(usable)} [1]: ").strip() or "1"
            if a.isdigit() and 1 <= int(a) <= len(usable):
                chosen = usable[int(a) - 1]
                break
            out("  please enter a number from the list")

    mdl = model or ""
    if not mdl and chosen.name == "ollama":
        mdl = chosen.models[0] if chosen.models else ""
        if interactive and len(chosen.models) > 1:
            a = ask(f"Ollama model [{mdl}]: ").strip()
            mdl = a or mdl
    cfg.update(provider=chosen.name, model=mdl)
    if projects_dir:
        cfg["projects_dir"] = projects_dir
    elif interactive:
        a = ask(f"Where should projects live? [{cfg['projects_dir']}]: ").strip()
        if a:
            cfg["projects_dir"] = a
    path = config.save(cfg)
    out(f"\nSaved preferences to {path} (no secrets stored).")
    out(f"Default provider: {chosen.name}" + (f" ({mdl})" if mdl else ""))
    out('Next: oresme doctor   then   oresme new "a 60 mm bracket with two M4 holes"')
    return 0
