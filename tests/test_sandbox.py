import sys
from pathlib import Path

import pytest

from oresme import sandbox


def test_scrub_env_drops_secrets():
    env = {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": "x", "AWS_SECRET_ACCESS_KEY": "y", "GITHUB_TOKEN": "z",
           "SSH_AUTH_SOCK": "s", "ORESME_PART_DENSITY": "{}", "ORESME_API_TOKEN": "t", "RANDOM": "1"}
    out = sandbox.scrub_env(env)
    assert out == {"PATH": "/bin", "HOME": "/h", "ORESME_PART_DENSITY": "{}"}


def test_none_mode_is_identity(tmp_path):
    assert sandbox.build_command(["python", "a.py"], tmp_path, "none") == ["python", "a.py"]


def test_docker_command_is_locked_down(tmp_path):
    w = tmp_path.resolve()
    ro = tmp_path.parent.resolve() / "fx"
    cmd = sandbox.build_command([sys.executable, "-m", "w", str(w / "design.py"), str(ro / "p.step"), "1.2"], w, "docker",
                                read_only_mounts=[ro], env={"ORESME_X": "1", "ANTHROPIC_API_KEY": "k", "PATH": "/bin"}, uid=1000)
    j = " ".join(cmd)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--user", "--pids-limit", "--memory"):
        assert flag in j
    assert f"{w}:/work:rw" in j and f"{ro}:/ro0:ro" in j
    assert "/work/design.py" in cmd and "/ro0/p.step" in cmd and "1.2" in cmd
    assert "ORESME_X=1" in j and "ANTHROPIC" not in j and "PATH=" not in j
    assert cmd[cmd.index("--entrypoint") + 1] == "python" and sys.executable not in cmd


def test_bad_mode_and_missing_docker(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        sandbox.resolve_mode("vm")
    monkeypatch.setattr(sandbox.shutil, "which", lambda n: None)
    with pytest.raises(RuntimeError, match="docker"):
        sandbox.run(["python", "-c", "1"], Path(tmp_path), "docker")


def test_none_run_scrubs(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    r = sandbox.run([sys.executable, "-c", "import os;print(os.environ.get('ANTHROPIC_API_KEY'))"], tmp_path, "none")
    assert r.stdout.strip() == "None"
