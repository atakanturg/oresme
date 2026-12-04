from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

WORKER = Path(__file__).with_name("_cad_worker.py")


class CadError(RuntimeError):
    pass


@dataclass
class CadResult:
    measurements: list[Measurement] = field(default_factory=list)
    step_path: Path | None = None


def run_cad_script(script: str, workdir: Path, density_g_cm3: float = 1.24, timeout: float = 120,
                   params: dict[str, float] | None = None, motion: dict | None = None, fixtures: list | None = None,
                   part_density: dict | None = None, part_color: dict | None = None) -> CadResult:
    """Execute a build123d script in a subprocess (time-limited, cwd confined to workdir)
    and return geometry measured from the resulting B-rep, never estimated by the model."""
    workdir = Path(workdir).resolve()      # the worker runs with cwd=workdir, so every path handed to it must be absolute
    workdir.mkdir(parents=True, exist_ok=True)
    fixtures = [{**f, "step": str(Path(f["step"]).resolve())} for f in fixtures or []]   # the worker runs with cwd=workdir
    script_path, step_path = workdir / "design.py", workdir / "design.step"
    script_path.write_text(script)
    import os
    env = {**os.environ, "ORESME_PART_DENSITY": json.dumps(part_density or {}), "ORESME_PART_COLOR": json.dumps(part_color or {})}
    argv = [sys.executable, str(WORKER), str(script_path), str(step_path), str(density_g_cm3),
            json.dumps(params or {}), json.dumps(motion)] + ([json.dumps(fixtures)] if fixtures else [])
    try:
        if os.environ.get("ORESME_SANDBOX", "none") != "none":     # opt-in: --sandbox docker (see oresme.sandbox)
            from oresme import sandbox
            argv = [sys.executable, "-m", "oresme.tools._cad_worker", *argv[2:]]
            proc = sandbox.run(argv, workdir, None, timeout, extra_env={"ORESME_PART_DENSITY": env["ORESME_PART_DENSITY"], "ORESME_PART_COLOR": env["ORESME_PART_COLOR"]})
        else:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=workdir, env=env)
    except subprocess.TimeoutExpired as e:
        raise CadError(f"script exceeded {timeout}s") from e
    if proc.returncode != 0:
        raise CadError(proc.stderr.strip()[-2000:] or f"exit {proc.returncode}")
    try:
        data = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as e:
        raise CadError(f"no measurements produced: {proc.stdout[-500:]}") from e
    if "error" in data:
        raise CadError(data["error"])
    src = "build123d B-rep"
    ms = [Measurement(k, float(v), Evidence.CALCULATED, src) for k, v in data.items()]
    return CadResult(ms, step_path)
