"""`oresme setup claude|codex`: print (default) or apply (--apply) the commands that register the Oresme MCP server with a host agent.

Never edits user configuration without --apply. Idempotent: an already registered `oresme` server is reported and left unchanged.
Registration goes through the host's own CLI (`claude mcp add`, `codex mcp add`), never by writing its config files."""
from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

SERVER = "oresme"
REPO = "atakanturg/oresme"      # GitHub repo that hosts .claude-plugin/marketplace.json
INTEGRATIONS = Path(__file__).resolve().parents[3] / "integrations"


def server_command() -> list[str]:
    """Absolute launcher for `oresme mcp`: the console script next to this interpreter, else `python -m oresme.cli mcp`."""
    exe = Path(sys.executable).with_name("oresme")
    if exe.exists():
        return [str(exe), "mcp"]
    found = shutil.which("oresme")
    return [found, "mcp"] if found else [sys.executable, "-m", "oresme.cli", "mcp"]


def commands(host: str, scope: str = "user") -> dict[str, list[str]]:
    cmd = server_command()
    if host == "claude":
        return {"check": ["claude", "mcp", "get", SERVER],
                "add": ["claude", "mcp", "add", "--transport", "stdio", "--scope", scope, SERVER, "--", *cmd]}
    if host == "codex":
        return {"check": ["codex", "mcp", "get", SERVER], "add": ["codex", "mcp", "add", SERVER, "--", *cmd]}
    raise ValueError(host)


def _registered(check: list[str], run) -> bool:
    try:
        r = run(check, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and SERVER in (r.stdout or "")


def run_host_setup(host: str, apply: bool = False, scope: str = "user", out: Callable[[str], None] = print,
                   run=subprocess.run, which=shutil.which) -> int:
    cmds = commands(host, scope)
    add = shlex.join(cmds["add"])
    if host == "claude":
        out("Claude Code, option A (plugin: MCP server + playbook skill + /oresme:new, /oresme:status). In a Claude Code session:")
        out(f"  /plugin marketplace add {REPO}")
        out("  /plugin install oresme@oresme")
        out("  (the plugin launches `oresme mcp` from your PATH; install it with: uv tool install \"oresme[mcp,cad]\")")
        out("Claude Code, option B (MCP server only):")
    else:
        out("Codex CLI (MCP server; Codex stores it in ~/.codex/config.toml [mcp_servers.oresme]):")
    out(f"  {add}")
    if host == "codex":
        src = INTEGRATIONS / "codex"
        if not src.is_dir():        # wheel install: the integration files live in the repository, not the package
            out(f"Playbook for Codex: get integrations/codex/ from https://github.com/{REPO} (AGENTS.md and skills/oresme), then:")
            src = Path("integrations/codex")
        else:
            out("Playbook for Codex: copy the skill and agent instructions (not done automatically):")
        out(f"  mkdir -p ~/.agents/skills && cp -R {src / 'skills' / 'oresme'} ~/.agents/skills/")
        out(f"  cp {src / 'AGENTS.md'} <your project>/AGENTS.md   (or merge it into an existing AGENTS.md)")
    if not apply:
        out("Nothing was changed. Re-run with --apply to register the MCP server through the host CLI.")
        return 0
    if not which(cmds["add"][0]):
        out(f"{cmds['add'][0]} is not installed or not on PATH; nothing was changed.")
        return 2
    if _registered(cmds["check"], run):
        out(f"An MCP server named '{SERVER}' is already registered with {host}; left unchanged.")
        return 0
    r = run(cmds["add"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    out((r.stdout or "").strip() or (r.stderr or "").strip())
    if r.returncode != 0:
        out(f"registration failed (exit {r.returncode}).")
        return 1
    out(f"Registered '{SERVER}' with {host}.")
    return 0
