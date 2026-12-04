import tomllib

from oresme.app import config, doctor
from oresme.app.detect import ProviderInfo
from oresme.app.setup import run_setup


def infos():
    return [ProviderInfo("claude-code", True, "ok"), ProviderInfo("codex", True, "no", note="run `codex login`"),
            ProviderInfo("ollama", True, "ok", ["qwen3.5:4b", "llama3.1"])]


def test_setup_noninteractive_saves_only_prefs(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path))
    out = []
    assert run_setup(provider="ollama", interactive=False, detect=infos, out=out.append) == 0
    data = tomllib.loads((tmp_path / "config.toml").read_text())
    assert data["provider"] == "ollama" and data["model"] == "qwen3.5:4b" and data["projects_dir"] == "~/Oresme"
    assert set(data) == {"provider", "model", "projects_dir", "editors"}
    assert config.exists()


def test_setup_rejects_unauthenticated_and_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path))
    out = []
    assert run_setup(provider="codex", interactive=False, detect=infos, out=out.append) == 2
    assert "codex login" in "\n".join(out)
    assert run_setup(provider="nope", interactive=False, detect=infos, out=out.append) == 2
    assert not config.exists()


def test_setup_interactive_choice(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path))
    answers = iter(["x", "2", "", "", ""])      # invalid, then pick 2nd usable (ollama), default model, default dir
    assert run_setup(interactive=True, ask=lambda _: next(answers), detect=infos, out=lambda s: None) == 0
    assert config.load()["provider"] == "ollama"


def test_setup_nothing_found(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path))
    none = lambda: [ProviderInfo("codex", False, note="install it")]
    out = []
    assert run_setup(interactive=False, detect=none, out=out.append) == 2
    assert "No usable AI" in "\n".join(out)


def test_doctor_table_has_fix_hints(monkeypatch):
    monkeypatch.setattr(doctor, "KICAD_CLI", "/nonexistent/kicad-cli")
    monkeypatch.setattr(doctor.shutil, "which", lambda n: None)
    out = []
    rc = doctor.run_doctor(lambda: [ProviderInfo("codex", False, note="install the Codex CLI")], out=out.append)
    text = "\n".join(out)
    assert rc == 1 and "FAIL" in text and "brew install ngspice" in text and "kicad.org" in text and "install the Codex CLI" in text
    assert "optional" in text   # docker
