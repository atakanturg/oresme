import json

from oresme.agent.report import write_delivery
from oresme.agent.state import DesignState
from oresme.app.server import parse_report
from oresme.calc.materials import get_material
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.spec import ProjectSpec
from oresme.harness.validation import Measurement


def state_for(tmp_path, metric, discipline="mechanical"):
    requirement = Requirement("R1", "check the design", metric, ">=", 1)
    spec = ProjectSpec("Test the delivery report", "Al6061-T6", [requirement], discipline=discipline)
    return DesignState(spec, get_material(spec.material), tmp_path, script="result = object()")


def test_delivery_replaces_old_geometry_and_evidence(tmp_path):
    st = state_for(tmp_path, "mass_g")
    st.step = tmp_path / "design.step"
    st.step.write_text("current geometry")
    st.step.with_name("parts.json").write_text("[]")
    st.built_hash = st.design_hash()
    st.record(Measurement("mass_g", 2, Evidence.CALCULATED, "CAD"))
    st.record(Measurement("min_wall_thickness_mm", 2, Evidence.CALCULATED, "CAD"))
    st.delivered = True
    st.delivered_hash = st.design_hash()

    path = write_delivery(st, 4)
    current = path.read_text()
    assert parse_report(current)["status"].startswith("VERIFIED")
    assert "- deliverable/design.step" in current and "- deliverable/parts.json" in current
    assert "ray-sampling" in current and "Static FEA" not in current
    assert (path.parent / "design.step").read_text() == "current geometry"
    (path.parent / "notes.txt").write_text("user file")

    st.script += "\n# edit after the build"
    stale = write_delivery(st, 5).read_text()
    parsed = parse_report(stale)
    assert parsed["status"].startswith("NOT VERIFIED")
    assert not st.delivered
    assert parsed["requirements"][0]["status"] == "UNMEASURED"
    assert any("obtain a current measurement" in item for item in parsed["not_verified"])
    assert "ray-sampling" not in stale
    for name in ("design.step", "materials.json", "parts.json"):
        assert f"deliverable/{name}" not in stale and not (path.parent / name).exists()
    assert (path.parent / "notes.txt").read_text() == "user file"


def test_passing_checks_for_edited_design_do_not_reuse_old_finish(tmp_path):
    st = state_for(tmp_path, "mass_g")
    st.delivered = True
    st.delivered_hash = st.design_hash()
    st.script += "\n# new design"
    st.step = tmp_path / "design.step"
    st.step.write_text("new geometry")
    st.built_hash = st.design_hash()
    st.record(Measurement("mass_g", 2, Evidence.CALCULATED, "CAD"))

    parsed = parse_report(write_delivery(st, 5).read_text())
    assert parsed["status"].startswith("NOT VERIFIED")
    assert parsed["requirements"][0]["status"] == "PASS"
    assert not st.delivered


def test_delivery_requires_geometry_even_if_measurements_pass(tmp_path):
    st = state_for(tmp_path, "mass_g")
    st.delivered = True
    st.delivered_hash = st.design_hash()
    st.record(Measurement("mass_g", 2, Evidence.CALCULATED, "CAD"))

    parsed = parse_report(write_delivery(st, 2).read_text())
    assert parsed["requirements"][0]["status"] == "PASS"
    assert "design files are missing" in parsed["status"]
    assert any("regenerate design.step" in item for item in parsed["not_verified"])
    assert not st.delivered


def test_delivery_keeps_required_electronics_gates_when_files_are_missing(tmp_path):
    st = state_for(tmp_path, "board_area_mm2", "electronics")
    st.spec.requirements.append(Requirement("R2", "route all nets", "unconnected_items", "==", 0))
    st.script = json.dumps({"circuit": {}})
    st.step = tmp_path / "missing.kicad_sch"
    st.pcb = tmp_path / "missing.kicad_pcb"
    st.built_hash = st.pcb_hash = st.design_hash()
    st.record(Measurement("board_area_mm2", 2, Evidence.ASSUMED, "rough layout estimate"))
    st.delivered = True

    report = write_delivery(st, 2).read_text()
    parsed = parse_report(report)
    findings = {r["id"]: r for r in parsed["requirements"]}
    assert parsed["status"].startswith("NOT VERIFIED")
    assert findings["R1"]["evidence"] == "assumed"
    for requirement in ("E-ERC-1", "E-PCB-1", "E-PCB-2"):
        assert findings[requirement]["status"] == "UNMEASURED"
        assert any(requirement in item for item in parsed["not_verified"])
    assert any("marked assumed" in item for item in parsed["not_verified"])
    assert "deliverable/design.json" in report
    assert "deliverable/design.py" not in report
    assert "deliverable/design.kicad_sch" not in report
    assert "deliverable/design.kicad_pcb" not in report
    assert "KiCad DRC checked" not in report


def test_delivery_lists_current_kicad_outputs_and_only_successful_renders(tmp_path, monkeypatch):
    st = state_for(tmp_path, "op:v(out)", "electronics")
    st.script = json.dumps({"circuit": {}})
    st.step = tmp_path / "design.kicad_sch"
    st.step.write_text("schematic")
    st.pcb = tmp_path / "design.kicad_pcb"
    st.pcb.write_text("board")
    st.pcb_hash = st.built_hash = st.design_hash()
    st.record(Measurement("op:v(out)", 2, Evidence.SIMULATED, "ngspice"))

    def render(_pcb, out):
        out.mkdir()
        (out / "board_2d.svg").write_text("<svg/>")
        (out / "board_top_3d.png").write_text("partial output")
        return {"board_2d.svg": str(out / "board_2d.svg"), "board_top_3d.png": {"error": "renderer failed"}}

    monkeypatch.setattr("oresme.tools.pcbrender.render_board", render)
    path = write_delivery(st, 3)
    report = path.read_text()
    for name in ("design.json", "design.kicad_sch", "design.kicad_pcb", "renders/board_2d.svg"):
        assert f"deliverable/{name}" in report and (path.parent / name).is_file()
    assert "board_top_3d.png" not in report
    assert not (path.parent / "renders/board_top_3d.png").exists()
    assert "Circuit simulations depend on" in report
    assert "KiCad DRC checked" not in report

    st.script += " "
    report = write_delivery(st, 4).read_text()
    for name in ("design.kicad_sch", "design.kicad_pcb", "renders/board_2d.svg"):
        assert f"deliverable/{name}" not in report and not (path.parent / name).exists()
