"""Manufacturing DFM (tools/mfg.py): deterministic fixtures with known answers, the spec -> rules wiring and the agent tools."""
import json
import math
from pathlib import Path

import pytest
from build123d import (Align, Axis, Box, BuildPart, BuildSketch, Cylinder, Locations, Mode, Plane, Rectangle, RectangleRounded, export_step, extrude,
                       fillet)

from oresme.harness.requirements import Evidence
from oresme.harness.rules import advisories, gate_requirements, mfg_process, rules_for
from oresme.harness.spec import ProjectSpec, spec_from_dict
from oresme.tools import mfg


def ev(shape, tmp_path, name, proc, **kw):
    step = tmp_path / f"{name}.step"
    export_step(shape, str(step))
    ms, det = mfg.analyze(step, proc, **kw)
    return {m.metric: m for m in ms}, det


def block_with_undercut():
    with BuildPart() as p:
        Box(50, 50, 30)
        with Locations((-12, 0, 15)):
            Box(20, 20, 20, mode=Mode.SUBTRACT)           # 10 mm deep pocket, open to +Z
        with Locations((15, 0, 10.5)):
            Box(8, 8, 9, mode=Mode.SUBTRACT)              # neck from the top ...
        with Locations((15, 0, 3)):
            Box(16, 16, 6, mode=Mode.SUBTRACT)            # ... into a wider chamber: its ceiling faces down (undercut)
    return p.part


def pocket_block(r):
    with BuildPart() as p:
        Box(50, 50, 30)
        with BuildSketch(Plane.XY.offset(15)):
            RectangleRounded(20, 20, r)
        extrude(amount=-10, mode=Mode.SUBTRACT)
    return p.part


def l_bracket(t=2.0, r=3.0, w=25.0, hole=False):
    with BuildPart() as p:
        with Locations((20, 0, t / 2)):
            Box(40, w, t)
        with Locations((t / 2, 0, 15)):
            Box(t, w, 30)
        fillet(p.edges().filter_by(Axis.Y).filter_by(lambda e: abs(e.center().X) < 1e-6 and abs(e.center().Z) < 1e-6), r + t)
        fillet(p.edges().filter_by(Axis.Y).filter_by(lambda e: abs(e.center().X - t) < 1e-6 and abs(e.center().Z - t) < 1e-6), r)
        if hole:
            with Locations((25, 0, t)):
                Cylinder(2.5, 3 * t, mode=Mode.SUBTRACT)
    return p.part


def molded_box(draft=2.0, floor=2.0, rib=None, hole=False):
    with BuildPart() as p:
        with BuildSketch(Plane.XY):
            Rectangle(60, 40)
        extrude(amount=20, taper=-draft)                  # wider at the open end: uniform wall, pulls cleanly along Z
        with BuildSketch(Plane.XY.offset(floor)):
            Rectangle(56, 36)
        extrude(amount=19, taper=-draft, mode=Mode.SUBTRACT)
        if rib:
            with Locations((0, 0, floor + 7)):
                Box(30, rib, 14)
        if hole:
            with Locations((0, 0, 10)):
                Cylinder(3, 80, rotation=(0, 90, 0), mode=Mode.SUBTRACT)
    return p.part


# ------------------------------------------------------------------ CNC
def test_cnc_unreachable_fraction_and_pocket_depth(tmp_path):
    m, det = ev(block_with_undercut(), tmp_path, "blk", "cnc")
    assert 0.02 < m["cnc_unreachable_all_fraction"].value < 0.15       # chamber ceiling/walls are hidden from all six directions
    assert m["cnc_unreachable_fraction"].value > m["cnc_unreachable_all_fraction"].value
    assert m["cnc_setups"].value == 2 and "+Z" in det["setups"]
    assert m["pocket_depth_ratio_max"].value == pytest.approx(15 / 16, abs=0.05)
    assert m["cnc_time_min_est"].evidence == Evidence.ASSUMED and m["cnc_cost_usd_est"].evidence == Evidence.ASSUMED
    assert m["cnc_unreachable_fraction"].evidence == Evidence.CALCULATED
    clean, _ = ev(pocket_block(1.0), tmp_path, "clean", "cnc")
    assert clean["cnc_unreachable_all_fraction"].value == 0 and clean["pocket_depth_ratio_max"].value == pytest.approx(0.5, abs=0.02)


def test_cnc_internal_radius_vs_cutter_gate(tmp_path):
    spec = lambda d: spec_from_dict({"objective": "x", "material": "Al6061-T6", "requirements": [], "process": "cnc", "cutter_dia_mm": d})
    for r, ok6 in ((1.0, False), (3.0, True)):
        m, _ = ev(pocket_block(r), tmp_path, f"r{r}", "cnc")
        assert m["min_internal_radius_mm"].value == pytest.approx(r, abs=0.01)
        gate = {g.id: g for g in gate_requirements(spec(6.0))}["M-CNC-1"]
        assert gate.satisfied_by(m["min_internal_radius_mm"].value) is ok6     # 6 mm cutter needs radius >= 3
        assert {g.id: g for g in gate_requirements(spec(2.0))}["M-CNC-1"].satisfied_by(m["min_internal_radius_mm"].value)
    sharp, _ = ev(block_with_undercut(), tmp_path, "sharp", "cnc")
    assert sharp["min_internal_radius_mm"].value == 0.0
    assert "M-CNC-1" not in {g.id for g in gate_requirements(spec_from_dict({"objective": "x", "material": "Al6061-T6", "requirements": []}))}   # inferred cnc: advice only


def test_cnc_drill_ratio_and_tap_hole(tmp_path):
    with BuildPart() as p:
        Box(40, 40, 30)
        with Locations((0, 0, 15)):
            Cylinder(3, 24, mode=Mode.SUBTRACT, align=(Align.CENTER, Align.CENTER, Align.MAX))
    m, det = ev(p.part, tmp_path, "drill", "cnc")
    assert m["drill_depth_ratio_max"].value == pytest.approx(4.0, abs=0.01)
    assert m["thread_hole_count"].value == 0
    with BuildPart() as q:
        Box(40, 40, 30)
        with Locations((0, 0, 15)):
            Cylinder(2.1, 5, mode=Mode.SUBTRACT, align=(Align.CENTER, Align.CENTER, Align.MAX))     # D4.2 = M5 tap drill, only 5 mm deep
    m2, det2 = ev(q.part, tmp_path, "tap", "cnc")
    assert m2["thread_hole_count"].value == 1 and any("M5" in n for n in det2["notes"])


# ------------------------------------------------------------------ sheet metal
def test_l_bracket_flat_length_matches_formula(tmp_path):
    t, r, K = 2.0, 3.0, 0.44
    m, det = ev(l_bracket(t, r, hole=True), tmp_path, "L", "sheet_metal", k_factor=K)
    expect = (40 - (r + t)) + (30 - (r + t)) + math.pi / 2 * (r + K * t)
    assert m["sheet_thickness_mm"].value == pytest.approx(t, abs=0.02)
    assert m["bend_count"].value == 1 and m["bend_radius_ratio_min"].value == pytest.approx(r / t, abs=0.02)
    assert m["flat_length_mm"].value == pytest.approx(expect, abs=0.05) and m["flat_width_mm"].value == pytest.approx(25, abs=0.05)
    assert m["flat_length_mm"].evidence == Evidence.CALCULATED                    # K given by the spec
    assert m["sm_hole_edge_ratio_min"].value == pytest.approx(10 / t, abs=0.05)   # hole edge 10 mm from the long sides
    assert m["sm_hole_bend_ratio_min"].value == pytest.approx((25 - 2.5 - 5) / t, abs=0.1)
    dxf = mfg.write_flat_dxf(det["flat"], tmp_path / "L.dxf")
    import ezdxf
    msp = ezdxf.readfile(str(dxf)).modelspace()
    assert len(msp.query('CIRCLE')) == 1 and len(msp.query('LINE[layer=="BEND"]')) == 2 and len(msp.query('LWPOLYLINE')) == 1
    assert msp.query("CIRCLE").first.dxf.radius == pytest.approx(2.5, abs=0.01)


def test_flat_length_is_assumed_without_k_and_rejects_non_sheet(tmp_path):
    m, _ = ev(l_bracket(), tmp_path, "L2", "sheet_metal")
    assert m["flat_length_mm"].evidence == Evidence.ASSUMED
    blk, det = ev(pocket_block(1.0), tmp_path, "notsheet", "sheet_metal")
    assert blk["sheet_constant_fraction"].value < 0.6 and not det["flat"]["ok"] and "flat_length_mm" not in blk


def test_bend_radius_rule_uses_material_table(tmp_path):
    m, _ = ev(l_bracket(2.0, 1.0), tmp_path, "tight", "sheet_metal", k_factor=0.4)       # r/t = 0.5
    ms = list(m.values())
    for mat, bad in (("Al6061-T6", True), ("Steel-1018", False)):
        spec = spec_from_dict({"objective": "x", "material": mat, "requirements": [], "process": "sheet_metal"})
        assert any("M-SM-1" in a for a in advisories(spec, ms)) is bad
    spec = spec_from_dict({"objective": "x", "material": "Steel-1018", "requirements": [], "process": "sheet_metal", "sheet_thickness_mm": 3})
    g = {x.id: x for x in gate_requirements(spec)}
    assert not (g["M-SM-7"].satisfied_by(2.0) and g["M-SM-8"].satisfied_by(2.0)) and g["M-SM-7"].satisfied_by(3.0) and g["M-SM-8"].satisfied_by(3.0)


# ------------------------------------------------------------------ injection mold
def test_draft_zero_vs_two_degrees(tmp_path):
    m0, d0 = ev(molded_box(draft=0), tmp_path, "m0", "injection_mold")
    m2, d2 = ev(molded_box(draft=2), tmp_path, "m2", "injection_mold")
    assert m0["min_draft_deg"].value < 0.2 and m0["draft_under1_fraction"].value > 0.9 and m0["undercut_count"].value == 0
    assert m2["min_draft_deg"].value == pytest.approx(2.0, abs=0.1) and m2["draft_under1_fraction"].value < 0.05 and m2["undercut_count"].value == 0
    assert d2["pull"] == [0.0, 0.0, 1.0]
    spec = spec_from_dict({"objective": "x", "material": "ABS", "requirements": [], "process": "injection_mold", "draft_deg": 1.5})
    g = {x.id: x for x in gate_requirements(spec)}
    assert not g["M-MOLD-2"].satisfied_by(m0["min_draft_deg"].value) and g["M-MOLD-2"].satisfied_by(m2["min_draft_deg"].value)
    assert "M-MOLD-1" in g and g["M-MOLD-1"].comparator == "=="                  # undercut gate only because process is explicit


def test_side_hole_is_an_undercut_and_gate(tmp_path):
    m, det = ev(molded_box(hole=True), tmp_path, "side", "injection_mold")
    assert m["undercut_count"].value >= 1 and det["notes"]
    spec = spec_from_dict({"objective": "x", "material": "ABS", "requirements": [], "process": "injection_mold"})
    assert not {x.id: x for x in gate_requirements(spec)}["M-MOLD-1"].satisfied_by(m["undercut_count"].value)


def test_wall_ratio_and_rib_ratio(tmp_path):
    uni, _ = ev(molded_box(), tmp_path, "uni", "injection_mold")
    thick, _ = ev(molded_box(floor=6), tmp_path, "thick", "injection_mold")
    assert uni["wall_ratio"].value < 1.3 and "rib_wall_ratio" not in uni
    assert thick["wall_ratio"].value > 2.3                                         # 6 mm floor on 2 mm walls
    thin_rib, _ = ev(molded_box(rib=1.0), tmp_path, "rib1", "injection_mold")
    fat_rib, _ = ev(molded_box(rib=1.5), tmp_path, "rib15", "injection_mold")
    assert thin_rib["rib_wall_ratio"].value < 0.6 < fat_rib["rib_wall_ratio"].value    # 1.0/2 vs 1.5/2 mm
    spec = spec_from_dict({"objective": "x", "material": "ABS", "requirements": [], "process": "injection_mold"})
    assert any("M-MOLD-4" in a for a in advisories(spec, list(fat_rib.values())))


# ------------------------------------------------------------------ wiring
def test_process_inference_and_spec_fields():
    s = lambda **k: spec_from_dict({"objective": "x", "requirements": [], **k})
    assert mfg_process(s(material="Al6061-T6")) == "cnc" and mfg_process(s(material="PLA")) is None
    assert mfg_process(s(material="ABS", process="injection_mold")) == "injection_mold" and mfg_process(s(material="SS304", process="bogus")) == "cnc"
    sp = s(material="ABS", process="Injection mold", draft_deg=-3, cutter_dia_mm="6")
    assert sp.process == "injection_mold" and sp.draft_deg is None and sp.cutter_dia_mm is None            # default-safe parsing
    ids = {r.id for r in rules_for(s(material="ABS", process="injection_mold"))}
    assert not any(i.startswith("P-3D") or i.startswith("P-FDM") for i in ids)                       # print rules off for a mould part
    assert any(i.startswith("P-FDM") for i in {r.id for r in rules_for(s(material="ABS"))})


def test_agent_tools_run_in_build_and_report(tmp_path):
    from oresme.agent.state import DesignState
    from oresme.agent.tools import Toolbox
    from oresme.calc.materials import get_material
    from oresme.harness.history import ProjectHistory
    spec = spec_from_dict({"objective": "bracket", "material": "Steel-1018", "requirements": [], "process": "sheet_metal", "sheet_thickness_mm": 2, "k_factor": 0.44})
    st = DesignState(spec, get_material("Steel-1018"), tmp_path)
    tb = Toolbox(st, ProjectHistory(tmp_path))
    script = ("from build123d import *\nt=2.0\nwith BuildPart() as p:\n    with Locations((20,0,t/2)): Box(40,25,t)\n    with Locations((t/2,0,15)): Box(t,25,30)\n"
              "    fillet(p.edges().filter_by(Axis.Y).filter_by(lambda e: abs(e.center().X)<1e-6 and abs(e.center().Z)<1e-6), 5)\n"
              "    fillet(p.edges().filter_by(Axis.Y).filter_by(lambda e: abs(e.center().X-t)<1e-6 and abs(e.center().Z-t)<1e-6), 3)\nresult=p.part\n")
    tb.call("set_design", {"script": script})
    out = tb.call("build", {})
    assert "sheet_metal DFM analysis recorded" in out
    have = {m.metric: m for m in st.current_measurements()}
    assert have["flat_length_mm"].value == pytest.approx(66.095, abs=0.06)
    fp = tb.call("flat_pattern", {})
    assert "flat pattern 66.0" in fp and "from spec" in fp
    assert "bend_count" in tb.call("mfg_check", {})
    assert tb.call("flat_pattern", {}) and "error" not in fp
    # thickness is gated by the spec: 2 mm sheet passes the +-0.05 mm gates
    rep = {r.id: r for r in gate_requirements(spec)}
    assert rep["M-SM-7"].satisfied_by(have["sheet_thickness_mm"].value) and rep["M-SM-8"].satisfied_by(have["sheet_thickness_mm"].value)


def test_export_writes_mfg_md_and_dxf(tmp_path):
    proj = tmp_path / "p"
    (proj / ".oresme").mkdir(parents=True)
    (proj / ".oresme" / "history.jsonl").write_text(json.dumps({"kind": "spec", "material": "Steel-1018", "process": "sheet_metal", "k_factor": 0.44}) + "\n")
    export_step(l_bracket(hole=True), str(proj / "design.step"))
    out = tmp_path / "out"; out.mkdir()
    files = mfg.export_mfg(proj, out)
    assert set(files) == {"MFG.md", "flat_pattern.dxf"} and (out / "flat_pattern.dxf").stat().st_size > 0
    md = (out / "MFG.md").read_text()
    assert "assumed" in md.lower() and "Flat pattern" in md
    (proj / ".oresme" / "history.jsonl").write_text(json.dumps({"kind": "spec", "material": "PLA"}) + "\n")
    assert mfg.export_mfg(proj, out) == {}                                           # print project: nothing written


def test_manufacturing_knowledge_loaded_per_process():
    from oresme.agent.runner import manufacturing_rules
    s = lambda **k: spec_from_dict({"objective": "x", "requirements": [], **k})
    assert "undercut" in manufacturing_rules(s(material="Al6061-T6"))
    assert "K ~" in manufacturing_rules(s(material="Steel-1018", process="sheet_metal"))
    assert "Draft" in manufacturing_rules(s(material="ABS", process="injection_mold"))
    assert manufacturing_rules(s(material="PLA")) == ""
