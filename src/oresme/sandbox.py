"""Sandbox plumbing for agent-authored code (CAD scripts, sims). Modes: `none` (scrubbed-env subprocess) and `docker`.

`none` is NOT a security boundary: it only removes credentials from the environment. `docker` adds --network none, read-only root,
non-root user, dropped capabilities and a single project mount. The command line is built here and tested without a daemon;
actually launching containers needs Docker and the image (see Dockerfile) and is untested in CI.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

MODES = ("none", "docker")
DEFAULT_IMAGE = "oresme:local"
ALLOW = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TERM", "PYTHONHASHSEED", "VIRTUAL_ENV", "SYSTEMROOT", "PYTHONPATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "XDG_CACHE_HOME", "LC_CTYPE"}
DENY_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|COOKIE|SESSION|AUTH|^AWS_|^AZURE_|^GOOGLE_|^GCP_|^GH_|^GITHUB_|"
                     r"^SSH_|^ANTHROPIC_|^OPENAI_|^CODEX_|^CLAUDE|^NPM_|^PYPI_|^HF_|^DOCKER_)", re.I)
ORESME_PREFIX = "ORESME_"      # tool-internal, non-secret knobs (ORESME_PART_DENSITY ...) pass through


def scrub_env(env: dict[str, str] | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Allow-list environment: ORESME_* knobs and a few basics survive unless the name looks like a credential."""
    src = dict(os.environ if env is None else env)
    out = {k: v for k, v in src.items() if (k in ALLOW or k.startswith(ORESME_PREFIX)) and not DENY_RE.search(k)}
    out.update(extra or {})
    return out


def resolve_mode(mode: str | None = None) -> str:
    m = (mode or os.environ.get("ORESME_SANDBOX") or "none").lower()
    if m not in MODES:
        raise ValueError(f"sandbox must be one of {MODES}, got {m!r}")
    return m


def _map(arg: str, workdir: Path, ro: list[Path]) -> str:
    """Rewrite a host path under workdir to /work/..., under an extra read-only root to /ro<i>/...; leave other args alone."""
    try:
        p = Path(arg)
        if p.is_absolute():
            try:
                return "/work/" + p.relative_to(workdir).as_posix() if p != workdir else "/work"
            except ValueError:
                for i, r in enumerate(ro):
                    if p == r or r in p.parents:
                        return f"/ro{i}/" + p.relative_to(r).as_posix() if p != r else f"/ro{i}"
    except (OSError, ValueError):
        pass
    return arg


def build_command(argv: list[str], workdir: Path, mode: str = "none", image: str = DEFAULT_IMAGE, read_only_mounts: list[Path] | None = None,
                  env: dict[str, str] | None = None, memory: str = "4g", cpus: str = "2", pids: int = 256, uid: int | None = None) -> list[str]:
    """argv for subprocess. `none`: argv unchanged. `docker`: a locked-down `docker run` where host paths under workdir are
    remapped to /work and the first element (host interpreter) is replaced by `python`."""
    mode = resolve_mode(mode)
    if mode == "none":
        return list(argv)
    workdir = Path(workdir).resolve()
    ro = [Path(p).resolve() for p in read_only_mounts or []]
    uid = os.getuid() if uid is None and hasattr(os, "getuid") else (uid or 1000)
    gid = os.getgid() if hasattr(os, "getgid") else 1000
    cmd = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=512m",
           "--user", f"{uid}:{gid}", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", memory, "--cpus", cpus, "--pids-limit", str(pids),
           "-v", f"{workdir}:/work:rw", "-w", "/work", "-e", "HOME=/tmp", "-e", "MPLCONFIGDIR=/tmp"]
    for i, r in enumerate(ro):
        cmd += ["-v", f"{r}:/ro{i}:ro"]
    for k, v in scrub_env(env).items():
        if k.startswith(ORESME_PREFIX):          # only tool knobs enter the container; host PATH/HOME must not
            cmd += ["-e", f"{k}={v}"]
    cmd += ["--entrypoint", "python", image]
    rest = [_map(a, workdir, ro) for a in argv[1:]]
    return cmd + rest


def run(argv: list[str], workdir: Path, mode: str | None = None, timeout: float = 120, image: str = DEFAULT_IMAGE,
        read_only_mounts: list[Path] | None = None, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run argv under the chosen sandbox with a scrubbed environment. Raises RuntimeError if docker is requested but missing."""
    mode = resolve_mode(mode)
    if mode == "docker" and not shutil.which("docker"):
        raise RuntimeError("--sandbox docker requested but `docker` is not on PATH (install Docker or use --sandbox none)")
    cmd = build_command(argv, workdir, mode, image, read_only_mounts, env={**os.environ, **(extra_env or {})})
    env = scrub_env(extra=extra_env) if mode == "none" else None
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=workdir if mode == "none" else None, env=env,
                          stdin=subprocess.DEVNULL)
