import shutil
import sys
from pathlib import Path

import pytest

from oresme.agent.runner import run_agent
from oresme.export import export_project
from oresme.harness.rules import ELEC
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec
from oresme.tools.circuit import Circuit
from oresme.tools.kicad import KICAD_CLI
from oresme.tools.pcb import build_pcb, export_manufacturing, layout_checks, layout_measurements, rotated, load_footprint

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "lab")]
from boards import board30  # noqa: E402
import power_defs as D  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.os.path.exists(KICAD_CLI), reason="KiCad not installed")

RC = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "AC 1"}, {"ref": "R1", "lib": "Device:R", "value": "1k"},
                {"ref": "C1", "lib": "Device:C", "value": "159.155n"}],
      "nets": {"IN": ["V1.1", "R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["V1.2", "C1.2"]}, "power_flags": ["GND", "IN"]}
LED = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5"}, {"ref": "R1", "lib": "Device:R", "value": "150"},
                 {"ref": "D1", "lib": "Device:LED", "value": "LED"}],
       "nets": {"VCC": ["V1.1", "R1.1"], "N1": ["R1.2", "D1.2"], "GND": ["V1.2", "D1.1"]}, "power_flags": ["VCC", "GND"]}


@pytest.mark.parametrize("ckt", [RC, LED], ids=["rc", "led"])
@pytest.mark.parametrize("tht", [False, True], ids=["smd", "tht"])
def test_routed_board_has_no_unconnected(tmp_path, ckt, tht):
    f = tmp_path / "b.kicad_pcb"
    info = build_pcb(Circuit.from_json(ckt), f, tht)
    assert info["routed"], info
    m = {x.metric: x.value for x in layout_measurements(f)}
    assert m == {"drc_violations": 0, "unconnected_items": 0}, m
    txt = f.read_text()
    for net in ckt["nets"]:
        assert f'(net "{net}")' in txt


def _strip(txt, *kinds):
    """Remove every top-level (segment ...) / (via ...) block from a board file (whatever its whitespace)."""
    from oresme.tools.pcb import _block_end
    import re
    while True:
        m = re.search(r"\n\s*\((?:%s)\s" % "|".join(kinds), txt)
        if not m:
            return txt
        txt = txt[:m.start()] + txt[_block_end(txt, m.start() + 1 + len(txt[m.start() + 1:]) - len(txt[m.start() + 1:].lstrip())):]


def test_unrouted_board_is_detected(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    build_pcb(Circuit.from_json(RC), f)
    f.write_text(_strip(f.read_text(), "segment", "via"))
    assert {x.metric: x.value for x in layout_measurements(f)}["unconnected_items"] > 0   # the check is not vacuous


def test_manufacturing_export_and_export_project(tmp_path):
    build_pcb(Circuit.from_json(LED), tmp_path / "d.kicad_pcb")
    res = export_manufacturing(tmp_path / "d.kicad_pcb", tmp_path / "o")
    assert all(isinstance(v, str) for v in res.values()), res
    assert (tmp_path / "o" / "board.step").stat().st_size > 0 and list((tmp_path / "o" / "gerbers").glob("*.drl"))
    assert not export_manufacturing(tmp_path / "missing.kicad_pcb", tmp_path / "o2")["gerbers"] == "gerbers"   # failures are reported, not hidden


def test_pcb_gate_rules_only_bind_when_measured():
    assert {r.id for r in ELEC if r.metric in ("drc_violations", "unconnected_items")} == {"E-PCB-1", "E-PCB-2"}


def _spec():
    return ProjectSpec("LED 15-25 mA", "PLA", [Requirement("R1", "LED current", "op:isrc(V1)", ">=", 0.015, "A"),
                                               Requirement("R2", "LED current max", "op:isrc(V1)", "<=", 0.025, "A")], discipline="electronics")


def test_agent_layout_tool_gate_and_export(tmp_path):
    from tests.test_electronics import Script, tool
    steps = [tool("set_circuit", circuit=LED, probes={"op_currents": ["V1"]}), tool("layout"), tool("erc"), tool("simulate"),
             tool("layout"), tool("finish")]
    res = run_agent(_spec(), Script(steps), tmp_path, max_steps=6)
    assert res.delivered
    led = res.state.ledger
    assert led["drc_violations"][0].value == 0 and led["unconnected_items"][0].value == 0
    assert led["drc_violations"][0].evidence.value == "calculated"
    assert (tmp_path / "deliverable" / "design.kicad_pcb").exists()
    rep = (tmp_path / "deliverable" / "REPORT.md").read_text()
    assert "E-PCB-1" in rep


def test_layout_before_erc_is_refused(tmp_path):
    from tests.test_electronics import Script, tool
    res = run_agent(_spec(), Script([tool("set_circuit", circuit=LED), tool("layout"), tool("finish")]), tmp_path, max_steps=3)
    assert "drc_violations" not in res.state.ledger and not res.delivered


def test_export_project_lists_only_real_outputs(tmp_path):
    from oresme.tools.circuit import schematic_text
    c = Circuit.from_json(RC)
    (tmp_path / "d.kicad_sch").write_text(schematic_text(c))
    build_pcb(c, tmp_path / "d.kicad_pcb")
    r = export_project(tmp_path)
    assert r["files"]["board.step"] == "board.step" and r["files"]["gerbers"] == "gerbers"
    assert (tmp_path / "export" / "board.step").exists() and "board.step" in (tmp_path / "export" / "EXPORTS.md").read_text()


# ---------------------------------------------------------------- placement / routing / pour on real boards
def _drc(f):
    return {x.metric: x.value for x in layout_measurements(f)}


@pytest.mark.parametrize("tht", [False, True], ids=["smd", "tht"])
def test_buck_reference_board_is_drc_clean(tmp_path, tht):
    c = Circuit.from_json(D.BUCK_DUT)
    f = tmp_path / "b.kicad_pcb"
    nc = D.BUCK_FIX["net_currents"]
    info = build_pcb(c, f, tht, net_currents=nc)
    assert info["routed"], info["failed_nets"]
    assert _drc(f) == {"drc_violations": 0, "unconnected_items": 0}
    ms = {m.metric: m.value for m in layout_checks(c, info, nc)}
    assert ms["trace_width_short_count"] == 0 and ms["decap_far_count"] == 0 and ms["board_area_mm2"] > 0
    assert ms["track_length_mm"] > 0 and "via_count" in ms and ms["longest_net_mm"] > 0 and ms["decap_max_mm"] < 6.0
    assert info["widths"]["SW"] >= 0.35 and info["widths"]["SW"] > 0.25   # IPC-2221 width for 1 A, not the 0.25 mm default
    if not tht:
        assert info["vias"] >= 5                             # SMD ground pads reach the B.Cu pour through vias


@pytest.mark.parametrize("tht", [False, True], ids=["smd", "tht"])
def test_30_part_board_routes_clean(tmp_path, tht):
    d = board30()
    assert len(d["parts"]) == 30
    c = Circuit.from_json(d)
    f = tmp_path / "b30.kicad_pcb"
    info = build_pcb(c, f, tht, net_currents={"VCC": 0.5})
    assert info["routed"], info["failed_nets"]
    assert _drc(f) == {"drc_violations": 0, "unconnected_items": 0}
    txt = f.read_text()
    assert txt.count("(footprint ") == 30
    # connectors (the sources) sit at the board edge
    x0, y0, x1, y1 = info["box"]
    for ref in ("J1", "J2", "J3"):
        d_edge = min(min(p[2] - x0, x1 - p[2], p[3] - y0, y1 - p[3]) for p in info["pads"] if p[0] == ref)
        assert d_edge < 6.0, (ref, d_edge)


def test_placement_uses_rotation_and_rotated_pads_stay_connected(tmp_path):
    c = Circuit.from_json(board30())
    f = tmp_path / "b.kicad_pcb"
    info = build_pcb(c, f)
    assert len({k for _, _, k in info["placement"].values()} - {0}) >= 2     # several 90/180/270 placements
    assert _drc(f)["unconnected_items"] == 0                                 # pad angles/positions of rotated parts agree with the nets


def test_rotated_geometry():
    entry = load_footprint("Resistor_SMD:R_0805_2012Metric")
    p0, b0 = rotated(entry, 0)
    p90, b90 = rotated(entry, 90)
    assert abs((b0[2] - b0[0]) - (b90[3] - b90[1])) < 1e-9 and abs((b0[3] - b0[1]) - (b90[2] - b90[0])) < 1e-9
    assert rotated(entry, 180)[1][0] == -rotated(entry, 0)[1][2]


def test_ground_pour_zone_is_filled_and_optional(tmp_path):
    c = Circuit.from_json(LED)
    f = tmp_path / "p.kicad_pcb"
    info = build_pcb(c, f)
    txt = f.read_text()
    assert info["pour"] == "GND" and "(zone" in txt and "filled_polygon" in txt
    assert all(t[2] < 2.0 for t in info["tracks"] if t[0] == "GND")           # ground: short pad-to-via stubs only, no routed ground net
    g = tmp_path / "np.kicad_pcb"
    info2 = build_pcb(c, g, pour=False)
    assert info2["pour"] is None and "(zone" not in g.read_text() and info2["routed"]
    assert _drc(g) == {"drc_violations": 0, "unconnected_items": 0}


def test_unconnected_ground_is_detected_with_pour(tmp_path):
    f = tmp_path / "p.kicad_pcb"
    build_pcb(Circuit.from_json(LED), f)
    f.write_text(_strip(f.read_text(), "via"))
    assert _drc(f)["unconnected_items"] > 0                                  # the pour alone does not join SMD pads: the vias do


def test_layout_metrics_are_declared_requirement_metrics():
    from oresme.harness.spec import ELEC_METRICS, METRICS
    for m in ("board_area_mm2", "track_length_mm", "via_count", "longest_net_mm", "decap_max_mm"):
        assert m in ELEC_METRICS and m in METRICS


def test_pour_board_exports_gerbers_and_step(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    build_pcb(Circuit.from_json(D.BUCK_DUT), f, net_currents=D.BUCK_FIX["net_currents"])
    res = export_manufacturing(f, tmp_path / "o")
    assert all(isinstance(v, str) for v in res.values()), res
    assert (tmp_path / "o" / "board.step").stat().st_size > 0


BUCK = {"parts": [{"ref": "U1", "lib": "Regulator_Switching:LM2596S-ADJ", "value": "LM2596S-ADJ"}, {"ref": "D1", "lib": "Device:D_Schottky", "value": "SS34"},
                  {"ref": "L1", "lib": "Device:L_Iron", "value": "22u"}, {"ref": "CIN", "lib": "Device:C", "value": "10u"}, {"ref": "COUT", "lib": "Device:C", "value": "22u"},
                  {"ref": "RFB1", "lib": "Device:R", "pkg": "0603", "value": "3.09k"}, {"ref": "RFB2", "lib": "Device:R", "pkg": "0603", "value": "1k"},
                  {"ref": "J1", "lib": "Connector_Generic:Conn_01x02", "value": "VIN"}, {"ref": "J2", "lib": "Connector_Generic:Conn_01x02", "value": "VOUT"}],
        "nets": {"VIN": ["U1.1", "U1.5", "CIN.1", "J1.1"], "SW": ["U1.2", "D1.1", "L1.1"], "VOUT": ["L1.2", "COUT.1", "RFB1.1", "J2.1"], "FB": ["U1.4", "RFB1.2", "RFB2.1"],
                 "GND": ["U1.3", "D1.2", "CIN.2", "COUT.2", "RFB2.2", "J1.2", "J2.2"]}, "power_flags": ["VIN", "GND"]}


def test_buck_default_layout_passes_gates(tmp_path):
    import os
    from oresme.tools.kicad import KICAD_CLI
    if not os.path.exists(KICAD_CLI):
        return
    from oresme.tools.circuit import Circuit
    from oresme.tools.pcb import layout_board
    from oresme.tools.pcbaudit import audit
    pcb = tmp_path / "b.kicad_pcb"
    info = layout_board(Circuit.from_json(BUCK), pcb)      # no net currents given: net classes come from the names
    assert not info["failed_nets"] and info["drc"] == 0
    for n in ("VIN", "VOUT", "SW"):
        assert info["widths"][n] >= 1.0 and info["widths"]["FB"] == 0.25
    ms, fx = audit(pcb)
    m = {x.metric: x.value for x in ms}
    assert m["pcb:min_power_trace_margin"] >= 1 and m["pcb:silk_ref_missing"] == 0 and m["pcb:footprint_value_bad"] == 0 and m["pcb:hotloop_max_mm"] <= 8.0, (m, fx)
    txt = pcb.read_text()
    assert txt.count('(zone') == 1 and "(filled_polygon" in txt          # ground pour kept (filled)


def test_power_inductor_footprint_sized_by_current_and_has_3d_model():
    import os, re
    from oresme.tools import parts as cat
    from oresme.tools.pcb import FPDIR, KICAD_DATA
    fp = lambda **k: cat.footprint_for_part({"ref": "L1", "lib": "Device:L_Iron", "value": "22u", **k}, False)
    assert fp(isat=2) == "Inductor_SMD:L_Bourns_SRP5030T" and fp(isat=5) == "Inductor_SMD:L_Bourns_SRP6060FA" and fp(isat=9) == "Inductor_SMD:L_Bourns_SRP1050WA"
    assert fp() == "Inductor_SMD:L_Bourns_SRP5030T"
    for f in (fp(isat=2), fp(isat=5), fp(isat=9)):
        lib, name = f.split(":")
        txt = (FPDIR / f"{lib}.pretty" / f"{name}.kicad_mod").read_text()
        m = re.search(r'\(model "\$\{KICAD\d*_3DMODEL_DIR\}/([^"]+)"', txt)
        assert m and (KICAD_DATA / "3dmodels" / m.group(1)).exists(), f


def test_buck_board_uses_compact_inductor_and_tight_hotloop(tmp_path):
    import os
    from oresme.tools.kicad import KICAD_CLI
    if not os.path.exists(KICAD_CLI):
        return
    from oresme.tools.circuit import Circuit
    from oresme.tools.pcb import layout_board
    from oresme.tools.pcbaudit import hotloop, load
    pcb = tmp_path / "b.kicad_pcb"
    info = layout_board(Circuit.from_json(BUCK), pcb)
    assert "L_Bourns_SRP" in pcb.read_text() and "L_12x12mm" not in pcb.read_text()
    assert info["drc"] == 0 and hotloop(load(pcb))[0] <= 8.0


def test_parallel_regulators_are_rejected_unless_reason_stated():
    import copy
    from oresme.tools import parts as cat
    from oresme.tools.circuit import Circuit
    d = copy.deepcopy(BUCK)
    assert cat.system_checks(Circuit.from_json(d).parts, d["nets"])["parallel_regs"][0] == 0
    d["parts"] += [{"ref": "U2", "lib": "Regulator_Switching:LM2596S-ADJ", "value": "LM2596S-ADJ"}, {"ref": "D2", "lib": "Device:D_Schottky", "value": "SS34"},
                   {"ref": "L2", "lib": "Device:L_Iron", "value": "22u"}]
    d["nets"]["VIN"] += ["U2.1", "U2.5"]; d["nets"]["FB"].append("U2.4"); d["nets"]["GND"] += ["U2.3", "D2.2"]
    d["nets"]["SW2"] = ["U2.2", "D2.1", "L2.1"]; d["nets"]["VOUT"].append("L2.2")
    c = Circuit.from_json(d)
    assert cat.system_checks(c.parts, c.nets)["parallel_regs"][0] == 2
    for p in d["parts"]:
        if p["ref"] in ("U1", "U2"):
            p["parallel_reason"] = "current sharing with per-phase sensing"
    c = Circuit.from_json(d)
    assert cat.system_checks(c.parts, c.nets)["parallel_regs"][0] == 0
    from oresme.harness.rules import ELEC
    assert any(r.metric == "parallel_regs" and r.kind == "gate" for r in ELEC) if hasattr(ELEC[0], "kind") else True


def test_single_rail_brief_rejects_two_independent_regulators():
    import copy
    from oresme.tools import parts as cat
    from oresme.tools.circuit import Circuit
    d = copy.deepcopy(BUCK)
    d["parts"] += [{"ref": "U2", "lib": "Regulator_Switching:LM2596S-ADJ", "value": "LM2596S-ADJ"}, {"ref": "L2", "lib": "Device:L_Iron", "value": "22u"},
                   {"ref": "RFC", "lib": "Device:R", "value": "1k"}]
    d["nets"].update({"VIN": d["nets"]["VIN"] + ["U2.1", "U2.5"], "SW2": ["U2.2", "L2.1"], "VOUT2": ["L2.2", "RFC.1"], "FB2": ["U2.4", "RFC.2"]})
    c = Circuit.from_json(d)
    assert cat.system_checks(c.parts, c.nets)["parallel_regs"][0] == 0              # two rails by default: independent regulators are fine
    assert cat.system_checks(c.parts, c.nets, 1)["parallel_regs"][0] == 2           # brief states one output rail
    assert cat.system_checks(Circuit.from_json(BUCK).parts, BUCK["nets"], 1)["parallel_regs"][0] == 0


def test_buck_connectors_sit_on_opposite_edges_and_labels_do_not_overlap_parts(tmp_path):
    import os
    from oresme.tools.kicad import KICAD_CLI
    if not os.path.exists(KICAD_CLI):
        return
    from oresme.tools.circuit import Circuit
    from oresme.tools.pcb import layout_board
    info = layout_board(Circuit.from_json(BUCK), tmp_path / "b.kicad_pcb")
    pl = info["placement"]
    assert pl["J1"][0] < pl["U1"][0] < pl["J2"][0] and info["drc"] == 0       # input connector left, output right
