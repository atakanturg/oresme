"""PCB quality gates (tools/pcbaudit.py): synthetic boards, no KiCad needed."""
from oresme.harness.rules import ELEC, pcb_brief
from oresme.harness.requirements import Requirement
from oresme.tools.pcbaudit import audit

def fp(ref, lib, val, x, y, pads, silk=True):
    lay = "F.SilkS" if silk else "F.Fab"
    ps = "".join(f'(pad "{n}" smd rect (at 0 0) (net "{net}"))' if (dx, dy) == (0, 0) else f'(pad "{n}" smd rect (at {dx} {dy}) (net "{net}"))' for n, dx, dy, net in pads)
    return f'(footprint "{lib}" (layer "F.Cu") (at {x} {y} 0) (property "Reference" "{ref}" (at 0 0) (layer "{lay}")) (property "Value" "{val}" (at 0 0) (layer "F.Fab")) {ps})'

def board(parts, segs=""):
    return "(kicad_pcb " + "".join(parts) + segs + ")"

def seg(net, w): return f'(segment (start 0 0) (end 5 0) (width {w}) (layer "F.Cu") (net "{net}"))'

def run(tmp_path, parts, segs="", nc=None):
    p = tmp_path / "b.kicad_pcb"; p.write_text(board(parts, segs))
    ms, fx = audit(p, nc)
    return {m.metric: m.value for m in ms}, fx

GOOD = [fp("C1", "Capacitor_SMD:C_0805_2012Metric", "10u", 0, 0, [("1", 0, 0, "VIN")])]

def test_trace_width(tmp_path):
    m, fx = run(tmp_path, GOOD, seg("VIN", 0.25))
    assert m["pcb:min_power_trace_margin"] < 1 and any("widen VIN to >= 0.3" in f for f in fx)
    m, _ = run(tmp_path, GOOD, seg("VIN", 0.5) + seg("SIG", 0.1))
    assert m["pcb:min_power_trace_margin"] >= 1
    m, fx = run(tmp_path, GOOD, seg("N1", 0.25), nc={"N1": 3.0})      # declared current, odd name
    assert m["pcb:min_power_trace_margin"] < 0.25 and "N1" in fx[0]

def test_footprint_value(tmp_path):
    bad = [fp("C1", "Capacitor_SMD:C_0805_2012Metric", "1000u", 0, 0, []), fp("C2", "Capacitor_SMD:CP_Elec_6.3x5.4", "6800u", 9, 0, []),
           fp("C3", "Capacitor_SMD:C_0603_1608Metric", "10u", 18, 0, [])]
    m, _ = run(tmp_path, bad)
    assert m["pcb:footprint_value_bad"] == 2
    m, _ = run(tmp_path, [fp("C1", "Capacitor_SMD:C_0805_2012Metric", "22u", 0, 0, [])])
    assert m["pcb:footprint_value_bad"] == 0
    m, fx = run(tmp_path, [fp("L1", "Inductor_SMD:L_0805_2012Metric", "10u", 0, 0, [("1", 0, 0, "SW")])], nc={"SW": 3.0})
    assert m["pcb:footprint_value_bad"] == 1

def test_silk(tmp_path):
    m, fx = run(tmp_path, [fp("R1", "R_0603", "1k", 0, 0, [], silk=False), fp("R2", "R_0603", "1k", 5, 0, [])])
    assert m["pcb:silk_ref_missing"] == 1 and "R1" in fx[0]

def buck(dist):
    return [fp("U1", "SOIC", "LM2596", 0, 0, [("1", 0, 0, "VIN"), ("2", 0, 2, "SW")]),
            fp("L1", "L", "33u", dist, 0, [("1", 0, 0, "SW"), ("2", 5, 0, "VOUT")]),
            fp("D1", "D", "SS34", dist, 4, [("1", 0, 0, "SW"), ("2", 0, 3, "GND")]),
            fp("C1", "C", "100u", 3, 0, [("1", 0, 0, "VIN")])]

def test_hotloop(tmp_path):
    m, _ = run(tmp_path, buck(5)); assert m["pcb:hotloop_max_mm"] <= 8
    m, fx = run(tmp_path, buck(18)); assert m["pcb:hotloop_max_mm"] > 8 and any("inductor" in f for f in fx)

def test_rules_bind_for_pcb_brief():
    ids = {r.id for r in ELEC if r.tier == "gate"}
    assert {"E-PCB-1", "E-PCB-2", "E-PCB-3", "E-PCB-6", "E-PCB-7", "E-PCB-8", "E-PCB-9"} <= ids
    class S: requirements = [Requirement("R", "x", "unconnected_items", "==", 0.0, "")]
    assert pcb_brief(S)
    class T: requirements = [Requirement("R", "x", "pwr:efficiency_pct", ">=", 80.0, "%")]
    assert not pcb_brief(T)


def test_render_board(tmp_path):
    import shutil
    from oresme.tools.kicad import KICAD_CLI
    from oresme.tools.pcbrender import _strip_zones, render_board
    assert "(zone" not in _strip_zones("(kicad_pcb\n\t(a)\n\t(zone (x (y)) (z))\n\t(b)\n)") and "(b)" in _strip_zones("(kicad_pcb\n\t(a)\n\t(zone (x (y)) (z))\n\t(b)\n)")
    if not shutil.os.path.exists(KICAD_CLI):
        return
    from oresme.tools.circuit import Circuit
    from oresme.tools.pcb import build_pcb
    LED = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5"}, {"ref": "R1", "lib": "Device:R", "value": "150"}, {"ref": "D1", "lib": "Device:LED", "value": "LED"}],
           "nets": {"VCC": ["V1.1", "R1.1"], "N1": ["R1.2", "D1.2"], "GND": ["V1.2", "D1.1"]}, "power_flags": ["VCC", "GND"]}
    build_pcb(Circuit.from_json(LED), tmp_path / "d.kicad_pcb", silk_refs=True)
    r = render_board(tmp_path / "d.kicad_pcb", tmp_path / "r")
    assert all(isinstance(v, str) for v in r.values()), r


def test_power_floor_without_currents(tmp_path):
    m, fx = run(tmp_path, GOOD, seg("VIN", 0.25), nc={})
    assert m["pcb:min_power_trace_margin"] < 1 and any("VIN" in f for f in fx)
    ms, _ = audit(tmp_path / "b.kicad_pcb", {}, default_a=0.0)      # even if a caller passes 0 the floor applies
    assert {m.metric: m.value for m in ms}["pcb:min_power_trace_margin"] < 1
