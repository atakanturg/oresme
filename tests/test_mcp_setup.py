"""`oresme setup claude|codex`: prints by default, applies only with --apply, idempotent; integration files are well-formed."""
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

from oresme.app.hosts import commands, run_host_setup

ROOT = Path(__file__).resolve().parents[1]


class FakeRun:
    def __init__(self, registered: bool):
        self.registered, self.calls = registered, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[2] == "get":
            return SimpleNamespace(returncode=0 if self.registered else 1, stdout="oresme\n" if self.registered else "", stderr="")
        return SimpleNamespace(returncode=0, stdout="added", stderr="")


def test_print_only_never_runs_anything():
    out, run = [], FakeRun(False)
    assert run_host_setup("claude", apply=False, out=out.append, run=run, which=lambda x: "/bin/" + x) == 0
    assert run.calls == []
    text = "\n".join(out)
    assert "/plugin marketplace add" in text and "claude mcp add --transport stdio --scope user oresme --" in text


def test_apply_is_idempotent():
    for host in ("claude", "codex"):
        run = FakeRun(registered=True)
        assert run_host_setup(host, apply=True, out=lambda s: None, run=run, which=lambda x: "/bin/" + x) == 0
        assert all(c[2] == "get" for c in run.calls)            # already there: nothing added
        run = FakeRun(registered=False)
        assert run_host_setup(host, apply=True, out=lambda s: None, run=run, which=lambda x: "/bin/" + x) == 0
        assert run.calls[-1] == commands(host)["add"]


def test_apply_without_host_cli():
    run = FakeRun(False)
    assert run_host_setup("codex", apply=True, out=lambda s: None, run=run, which=lambda x: None) == 2 and run.calls == []


def test_integration_files_are_consistent():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    entry = next(p for p in market["plugins"] if p["name"] == "oresme")
    plugin_dir = ROOT / entry["source"]
    manifest = json.loads((plugin_dir / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "oresme"
    mcpj = json.loads((plugin_dir / ".mcp.json").read_text())
    assert mcpj["mcpServers"]["oresme"]["args"] == ["mcp"]
    for f in [plugin_dir / "skills" / "oresme" / "SKILL.md", ROOT / "integrations" / "codex" / "skills" / "oresme" / "SKILL.md"]:
        head = f.read_text().split("---")[1]
        assert "name: oresme" in head and "description:" in head
    for cmd in ("new.md", "status.md"):
        assert (plugin_dir / "commands" / cmd).read_text().startswith("---\ndescription:")
    cfg = tomllib.loads((ROOT / "integrations" / "codex" / "config.toml").read_text())
    assert cfg["mcp_servers"]["oresme"]["args"] == ["mcp"]
    for text in [(plugin_dir / "skills" / "oresme" / "SKILL.md").read_text(), (ROOT / "integrations" / "codex" / "AGENTS.md").read_text()]:
        assert "finish" in text and "concept" in text and "backer" in text and "weakest" in text
