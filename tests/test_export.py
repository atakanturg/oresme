import json
import subprocess
import sys
from pathlib import Path

import pytest

from oresme.export import export_mechanical

SCRIPT = "from build123d import *\nresult = Box(40, 20, 5) - Pos(10, 0, 0) * Cylinder(3, 5)\n"


def test_mechanical_export_roundtrips(tmp_path):
    (tmp_path / "design.py").write_text(SCRIPT)
    out = tmp_path / "out"; out.mkdir()
    res = export_mechanical(tmp_path, out)
    assert all(isinstance(v, str) for v in res.values()), res
    for k in ("step", "iges", "stl", "3mf", "glb", "dxf", "brep"):
        assert (out / f"model.{k}").stat().st_size > 0
    code = ("import sys\nfrom build123d import import_step, import_step\n"
            "s=import_step(sys.argv[1]); print(s.volume)")
    for ext in ("step",):
        v = float(subprocess.run([sys.executable, "-c", code, str(out / f"model.{ext}")], capture_output=True, text=True).stdout)
        assert v == pytest.approx(40 * 20 * 5 - 3.14159265 * 9 * 5, rel=1e-4)


def test_export_passes_state_fixtures_to_design(tmp_path):
    import json
    from build123d import Box, export_step
    fx = tmp_path / "servo.step"
    export_step(Box(10, 10, 10), str(fx))
    (tmp_path / "design.py").write_text(
        "from build123d import *\nbracket = Box(30, 30, 5) - Pos(0, 0, 2) * FIXTURES['servo'].moved(Location((0, 0, 0)))\nresult = bracket\n")
    (tmp_path / ".oresme").mkdir()
    (tmp_path / ".oresme" / "state.json").write_text(json.dumps({"fixtures": [{"name": "servo", "step": "servo.step", "pos": [0, 0, 0]}]}))
    out = tmp_path / "out"; out.mkdir()
    res = export_mechanical(tmp_path, out)
    assert "all" not in res, res
    assert (out / "model.step").stat().st_size > 0 and (out / "model.glb").stat().st_size > 0
