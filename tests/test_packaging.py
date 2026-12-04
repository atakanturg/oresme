import tomllib
from pathlib import Path

import oresme
from oresme.app import doctor


def test_knowledge_shipped_and_found():
    cfg = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert cfg["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]["knowledge"] == "oresme/knowledge"
    assert (oresme.knowledge_dir() / "printing.md").exists()


def test_doctor_linux_hints(monkeypatch):
    monkeypatch.setattr(doctor.sys, "platform", "linux")
    monkeypatch.setattr(doctor, "KICAD_CLI", "/nonexistent/kicad-cli")
    monkeypatch.setattr(doctor, "FREECAD_APP", "/nonexistent/FreeCAD.app")
    monkeypatch.setattr(doctor.shutil, "which", lambda n: None)
    txt = doctor.render(doctor.run_checks(lambda: []))
    assert "apt install kicad" in txt and "apt install ngspice" in txt and "/Applications" not in txt.replace("/Applications/PrusaSlicer", "")
