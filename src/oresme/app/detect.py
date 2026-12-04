"""Detect which AI providers the user already has, without handling credentials. We only run the CLIs' own
status commands and read their exit codes."""
from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class ProviderInfo:
    name: str                 # registry name: claude-code | codex | ollama
    found: bool
    auth: str = "unknown"     # "ok" | "no" | "unknown"
    models: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def usable(self) -> bool:
        return self.found and self.auth != "no"


def _run(cmd: list[str], timeout: float = 8):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def detect_codex() -> ProviderInfo:
    if not shutil.which("codex"):
        return ProviderInfo("codex", False, note="install the Codex CLI, then run `codex login`")
    r = _run(["codex", "login", "status"])
    if r is None:
        return ProviderInfo("codex", True, "unknown")
    return ProviderInfo("codex", True, "ok" if r.returncode == 0 else "no",
                        note="" if r.returncode == 0 else "run `codex login`")


def detect_claude() -> ProviderInfo:
    if not shutil.which("claude"):
        return ProviderInfo("claude-code", False, note="install Claude Code, then run `claude` once to sign in")
    r = _run(["claude", "auth", "status"])
    if r is None or (r.returncode != 0 and not r.stdout.strip()):
        return ProviderInfo("claude-code", True, "unknown")
    try:
        ok = bool(json.loads(r.stdout).get("loggedIn", r.returncode == 0))
    except (json.JSONDecodeError, AttributeError):
        ok = r.returncode == 0
    return ProviderInfo("claude-code", True, "ok" if ok else "no", note="" if ok else "run `claude` and sign in")


def detect_ollama(host: str = "http://localhost:11434") -> ProviderInfo:
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=2) as r:
            models = [m["name"] for m in json.load(r).get("models", [])]
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return ProviderInfo("ollama", False, note="start the Ollama server (`ollama serve`)")
    return ProviderInfo("ollama", True, "ok", models, "" if models else "no models; run `ollama pull <model>`")


def detect_all() -> list[ProviderInfo]:
    return [detect_claude(), detect_codex(), detect_ollama()]
