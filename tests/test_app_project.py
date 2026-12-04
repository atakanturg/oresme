import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from oresme.app import project as P
from oresme.app.cli import main as app_main
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Completion

CUP = 'from build123d import *\nt = P["wall"]\nresult = Cylinder(20, 50) - Pos(0, 0, t) * Cylinder(20 - t, 50)\n'
SPEC = json.dumps({"material": "PLA", "frame_note": "Z up", "load_cases": [], "requirements": [
    {"id": "R1", "text": "valid", "metric": "is_valid", "comparator": "==", "target": 1},
    {"id": "R2", "text": "single solid", "metric": "solid_count", "comparator": "==", "target": 1}]})


def tool(name, **a):
    return "```tool\n" + json.dumps({"tool": name, "args": a}) + "\n```"


class Script:
    name = "script"
    def __init__(self, r): self.r = list(r); self.seen = []
    def available(self): return True
    def complete(self, m):
        self.seen.append(m)
        return Completion(self.r.pop(0), "script")


@pytest.fixture(autouse=True)
def no_freecad(monkeypatch):
    monkeypatch.setattr(P, "freecad_convert", lambda step, out: out.write_bytes(b"fcstd") or True)


def make(tmp_path, opened):
    p = Script(["mechanical", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    return P.create("a cup 40 mm wide", p, tmp_path, max_steps=5, opener=lambda cmd, **k: opened.append(cmd)), p


def test_new_mechanical_creates_editable_files_and_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(P.sys, "platform", "darwin")
    opened = []
    o, _ = make(tmp_path, opened)
    d = o.project
    assert d.name == "a-cup-40-mm-wide"
    for f in ("design.py", "params.json", "design.step", "design.FCStd", "REPORT.md"):
        assert (d / f).exists(), f
    assert o.result.delivered and o.summary.startswith("VERIFIED")
    assert "Still unproven" in o.summary and "Nothing here has been physically tested" in o.summary
    assert opened == [["open", "-a", "FreeCAD", str(d / "design.FCStd")]]
    st = P.load_state(d)
    assert set(st["files"]) == {"design.py", "params.json", "design.step", "design.FCStd"}
    assert P.user_changes(d, st) == []


def test_install_lists_only_current_files_and_preserves_failed_freecad_conversion(tmp_path, monkeypatch):
    work = tmp_path / "deliverable"
    work.mkdir()
    report = work / "REPORT.md"
    report.write_text("# Report\n\n## Files\n- deliverable/design.step\n")
    (work / "design.step").write_text("new STEP")
    project = tmp_path / "project"
    project.mkdir()
    (project / "design.FCStd").write_text("my FreeCAD design")
    (project / "params.json").write_text("my parameters")
    (project / "PRINT.md").write_text("old print report")
    for name in ("export", "print"):
        (project / name).mkdir()
        (project / name / "model.3mf").write_bytes(b"previous revision")
    spec = ProjectSpec("test", "PLA", [Requirement("R1", "mass", "mass_g", ">=", 1)])

    def failed_conversion(step, out):
        assert step.read_text() == "new STEP"
        out.write_bytes(b"partial file")
        return False

    monkeypatch.setattr(P, "freecad_convert", failed_conversion)
    res = SimpleNamespace(report_path=report, state=SimpleNamespace(spec=spec))
    P.install(project, res, {"discipline": "mechanical", "basename": "design"}, lambda _: None, spec)
    installed = (project / "REPORT.md").read_text()
    assert installed.endswith("## Files\n\n- design.step\n")
    history, = (project / "history").iterdir()
    assert (history / "design.FCStd").read_text() == "my FreeCAD design"
    assert (history / "params.json").read_text() == "my parameters"
    assert (history / "PRINT.md").read_text() == "old print report"
    for name in ("export", "print"):
        assert (history / name / "model.3mf").read_bytes() == b"previous revision"
    assert not any((project / name).exists() for name in ("design.FCStd", "params.json", "export", "print", "PRINT.md"))
    monkeypatch.setattr(P.sys, "platform", "darwin")
    opened = []
    P.open_in_app(project, {"discipline": "mechanical"}, lambda cmd, **kw: opened.append(cmd))
    assert opened == [["open", "-a", "FreeCAD", str(project / "design.step")]]


def test_install_preserves_existing_kicad_project_and_excludes_old_board(tmp_path):
    work = tmp_path / "deliverable"
    work.mkdir()
    report = work / "REPORT.md"
    report.write_text("# Report\n\n## Files\n- deliverable/design.kicad_sch\n")
    (work / "design.kicad_sch").write_text("new schematic")
    (work / "TEST_PLAN.md").write_text("new test plan")
    project = tmp_path / "project"
    project.mkdir()
    (project / "circuit.kicad_pcb").write_text("my PCB")
    (project / "circuit.kicad_pro").write_text("my project settings")
    spec = ProjectSpec("test", "PLA", [Requirement("R1", "gain", "gain", ">=", 1)], discipline="electronics")

    res = SimpleNamespace(report_path=report, state=SimpleNamespace(spec=spec))
    P.install(project, res, {"discipline": "electronics", "basename": "circuit"}, lambda _: None, spec)
    installed = (project / "REPORT.md").read_text()
    assert installed.endswith("## Files\n\n- circuit.kicad_sch\n- TEST_PLAN.md\n")
    assert not (project / "circuit.kicad_pcb").exists()
    history, = (project / "history").iterdir()
    assert (history / "circuit.kicad_pcb").read_text() == "my PCB"
    assert (project / "circuit.kicad_pro").read_text() == "my project settings"


def test_no_open_flag(tmp_path):
    opened = []
    p = Script(["mechanical", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    o = P.create("cup", p, tmp_path, max_steps=5, no_open=True, opener=lambda *a, **k: opened.append(a))
    assert opened == [] and o.opened is None


def test_edit_uses_user_version_and_keeps_history(tmp_path):
    o, _ = make(tmp_path, [])
    d = o.project
    mine = CUP.replace("Cylinder(20, 50)", "Cylinder(30, 50)").replace("20 - t", "30 - t") + "# my hand edit\n"
    (d / "design.py").write_text(mine)
    assert P.user_changes(d, P.load_state(d)) == ["design.py"]
    p = Script([SPEC, tool("set_design", script=mine, params={"wall": 3.0}), tool("build"), tool("finish")])
    events = []
    o2 = P.edit(d, "make the wall 3 mm", p, max_steps=4, on_event=events.append, no_open=True)
    assert any("edited by hand" in e and "design.py" in e for e in events)
    ctx = p.seen[1][1].content          # agent's first user message: describes the design
    assert "my hand edit" in ctx and "make the wall 3 mm" in ctx
    hist = list((d / "history").iterdir())
    assert len(hist) == 1 and (hist[0] / "design.py").read_text() == mine
    assert json.loads((d / "params.json").read_text())["wall"] == 3.0
    assert "my hand edit" in (d / "design.py").read_text()
    st = P.load_state(d)
    assert st["changes"] == ["make the wall 3 mm"] and P.user_changes(d, st) == [] and len(st["runs"]) == 2


def test_edit_failed_build_leaves_project_untouched(tmp_path):
    from oresme.tools.print3d import project_context

    o, _ = make(tmp_path, [])
    d = o.project
    before = (d / "design.py").read_text()
    (d / "export").mkdir()
    (d / "export" / "model.step").write_bytes(b"previous export")
    failed_spec = json.dumps({**json.loads(SPEC), "material": "Al6061-T6"})
    p = Script([failed_spec, tool("set_design", script="raise SystemExit(1)", params={}), tool("build"), tool("status")])
    with pytest.raises(P.AppError):
        P.edit(d, "break it", p, max_steps=3, no_open=True)
    assert (d / "design.py").read_text() == before and not (d / "history").exists()
    assert (d / "export" / "model.step").read_bytes() == b"previous export"
    assert project_context(d)["material"] == "PLA"


def test_edit_rejects_invalid_user_json(tmp_path):
    o, _ = make(tmp_path, [])
    (o.project / "params.json").write_text("{oops")
    with pytest.raises(P.AppError, match="params.json"):
        P.edit(o.project, "x", Script([]), no_open=True)


def test_classify_and_ask_fallback(tmp_path):
    assert P.classify("a 555 timer blinking an LED", Script(["electronics"])) == "electronics"
    assert P.classify("hm", Script(["I am not sure"])) is None
    with pytest.raises(P.AppError, match="--discipline"):
        P.create("hm", Script(["unsure"]), tmp_path)
    p = Script(["unsure", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    o = P.create("hm", p, tmp_path, ask=lambda _: "m", max_steps=5, no_open=True)
    assert o.result.delivered


RC = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "AC 1"}, {"ref": "R1", "lib": "Device:R", "value": "1k"},
                {"ref": "C1", "lib": "Device:C", "value": "159.155n"}],
      "nets": {"IN": ["V1.1", "R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["V1.2", "C1.2"]}, "power_flags": ["GND", "IN"]}


def test_new_electronics_without_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(P.sys, "platform", "darwin")
    opened = []
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 20 10 1meg"], probes={"ac": ["OUT"]}),
                tool("erc"), tool("simulate"),
                tool("claim", text="cutoff near 1 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=1000, tolerance=60),
                tool("finish")])
    o = P.create("an RC low-pass filter", p, tmp_path, discipline="electronics", max_steps=5,
                 opener=lambda cmd, **k: opened.append(cmd))
    d = o.project
    base = d.name
    assert (d / f"{base}.kicad_sch").exists() and (d / "design.json").exists()
    pro = json.loads((d / f"{base}.kicad_pro").read_text())
    assert pro["meta"]["filename"] == f"{base}.kicad_pro"
    assert o.result.delivered and "AGENT-AUTHORED" in (d / "REPORT.md").read_text()
    assert opened == [["open", "-a", "KiCad", str(d / f"{base}.kicad_pro")]]
    # the fixture-less context was given to the model
    assert "NO harness test fixture" in p.seen[0][1].content


def test_cli_list_and_missing_project(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path / "cfg"))
    from oresme.app import config
    cfg = config.load(); cfg.update(provider="ollama", projects_dir=str(tmp_path / "proj")); config.save(cfg)
    assert app_main(["list"]) == 0 and "no projects" in capsys.readouterr().out
    o, _ = make(tmp_path / "proj", [])
    assert app_main(["list"]) == 0 and "a-cup-40-mm-wide" in capsys.readouterr().out
    assert app_main(["edit", "nope", "x"]) == 2 and "no Oresme project" in capsys.readouterr().err


def test_legacy_cli_still_dispatches(monkeypatch):
    import oresme.cli as c
    monkeypatch.setenv("ORESME_CONFIG_DIR", "/nonexistent-dir")
    seen = {}
    monkeypatch.setattr(c, "legacy_main", lambda argv: seen.setdefault("a", argv) and 0)
    assert c.main(["make a bracket"]) == 0 and seen["a"] == ["make a bracket"]


def test_fit_around_board_adds_fixture_and_fit_gate(tmp_path):
    from build123d import Box, Pos, export_step
    src = tmp_path / "proj"
    (src / "export").mkdir(parents=True)
    (src / "x.kicad_pcb").write_text("")
    export_step(Box(20, 20, 4), str(src / "export" / "board.step"))
    lid_ok = 'from build123d import *\nresult = Pos(0, 0, 10) * Box(30, 30, 4)\n'
    lid_bad = 'from build123d import *\nresult = Pos(0, 0, 1) * Box(30, 30, 4)\n'
    out = tmp_path / "out"
    p = Script([SPEC, tool("set_design", script=lid_bad), tool("build"), tool("finish"),
                tool("set_design", script=lid_ok), tool("build"), tool("finish")])
    o = P.create("an enclosure lid for the board", p, out, max_steps=8, no_open=True, fit=src)
    assert (o.project / "fixtures" / "board.step").exists()
    assert P.load_state(o.project)["fixtures"][0]["name"] == "board"
    assert any("FIXTURES['board']" in m.content for call in p.seen for m in call)
    assert o.result.delivered                                    # the overlapping first attempt was refused, the clear one passed
    assert "FIT-1" in (o.project / "REPORT.md").read_text()


def test_electronics_child_fit_is_manual_not_unmeasurable_gate(tmp_path, monkeypatch):
    """An electronics child has no 3D geometry: a FIT-* interference gate would sit UNMEASURED forever and fail it (camp6 finding)."""
    monkeypatch.setattr(P.sys, "platform", "darwin")
    monkeypatch.setattr(P, "_dep_fixture", lambda src, project, n, iface=None: [{"name": "arm_base", "step": "x.step", "pos": [0, 0, 0], "placement": "t"}])
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 20 10 1meg"], probes={"ac": ["OUT"]}),
                tool("erc"), tool("simulate"),
                tool("claim", text="cutoff near 1 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=1000, tolerance=60),
                tool("finish")])
    o = P.create("an RC low-pass filter", p, tmp_path / "w", discipline="electronics", max_steps=5, opener=lambda cmd, **k: None,
                 fit_projects=[tmp_path])
    rep = (o.project / "REPORT.md").read_text()
    assert "FIT-arm_base" not in rep and "physical fit of the electronics against arm_base" in rep
