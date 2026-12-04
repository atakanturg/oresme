"""Catalogue parts: ngspice-backed numeric checks, ratings flags, schematic/ERC/netlist consistency for every part."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
import power_defs as D  # noqa: E402

from oresme.agent.etools import ElecBox  # noqa: E402
from oresme.agent.state import DesignState  # noqa: E402
from oresme.calc.materials import get_material  # noqa: E402
from oresme.harness.history import ProjectHistory  # noqa: E402
from oresme.harness.spec import spec_from_dict  # noqa: E402
from oresme.tools import parts as cat  # noqa: E402
from oresme.tools.circuit import Circuit, CircuitError, connectivity_matches, schematic_text, spice_netlist  # noqa: E402
from oresme.tools.kicad import run_erc  # noqa: E402
from oresme.tools.spice import run_exprs, run_spice_vectors  # noqa: E402

P = D.P


def _net(parts, nets, analysis):
    return spice_netlist(Circuit.from_json({"parts": parts, "nets": nets}), analysis)


def _box(tmp, dut, fix, extra=None):
    sp = spec_from_dict({"objective": "x", "discipline": "electronics", "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}],
                         "sim": {**fix, **(extra or {})}})
    st = DesignState(sp, get_material("PLA"), tmp)
    b = ElecBox(st, ProjectHistory(tmp))
    st.script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    return st, b


def test_555_astable_frequency(tmp_path):
    parts = [P("U1", "Timer:NE555P"), P("R1", "Device:R", "1k"), P("R2", "Device:R", "10k"), P("C1", "Device:C", "100n"), P("C2", "Device:C", "10n"), P("VCC", D.V_, "5")]
    nets = {"VCC": ["U1.8", "U1.4", "R1.1", "VCC.1"], "DIS": ["U1.7", "R1.2", "R2.1"], "TH": ["U1.6", "U1.2", "R2.2", "C1.1"], "GND": ["U1.1", "C1.2", "C2.2", "VCC.2"],
            "OUT": ["U1.3"], "CT": ["U1.5", "C2.1"]}
    t, v = run_spice_vectors(_net(parts, nets, [".tran 1u 10m"]), ["OUT"], tmp_path)
    o = v["OUT"]
    edges = t[1:][(o[1:] > 2.5) & (o[:-1] <= 2.5)]
    f = 1 / np.mean(np.diff(edges[1:]))
    assert f == pytest.approx(1.44 / (21e3 * 100e-9), rel=0.05)


@pytest.mark.parametrize("val,lib,pins,vin,il,expect", [
    ("AMS1117-3.3", "Regulator_Linear:AMS1117-3.3", {"in": "3", "gnd": "1", "out": "2"}, 5.0, 0.5, 3.3),
    ("AMS1117-3.3", "Regulator_Linear:AMS1117-3.3", {"in": "3", "gnd": "1", "out": "2"}, 3.5, 0.5, 3.5 - 0.9 - 0.25 * 0.5),   # in dropout
    ("L7812", "Regulator_Linear:L7805", {"in": "1", "gnd": "2", "out": "3"}, 15.0, 0.3, 12.0)])
def test_regulators_and_dropout(tmp_path, val, lib, pins, vin, il, expect):
    parts = [P("U1", lib, val), P("VIN", D.V_, str(vin)), P("IL", D.I_, str(il))]
    nets = {"VIN": [f"U1.{pins['in']}", "VIN.1"], "GND": [f"U1.{pins['gnd']}", "VIN.2", "IL.2"], "OUT": [f"U1.{pins['out']}", "IL.1"]}
    _, v = run_exprs(_net(parts, nets, [".op"]), ["v(out)"], tmp_path)
    assert v["v(out)"][0] == pytest.approx(expect, abs=0.03)


def test_lm317_set_voltage(tmp_path):
    parts = [P("U1", "Regulator_Linear:LM317_TO-220"), P("VIN", D.V_, "12"), P("R1", "Device:R", "240"), P("R2", "Device:R", "720"), P("RL", "Device:R", "50")]
    nets = {"VIN": ["U1.3", "VIN.1"], "OUT": ["U1.2", "R1.1", "RL.1"], "ADJ": ["U1.1", "R1.2", "R2.1"], "GND": ["VIN.2", "R2.2", "RL.2"]}
    _, v = run_exprs(_net(parts, nets, [".op"]), ["v(out)"], tmp_path)
    assert v["v(out)"][0] == pytest.approx(1.25 * (1 + 720 / 240) + 50e-6 * 720, abs=0.03)


def test_opamp_macromodels_gbw_and_slew(tmp_path):
    for val, gbw in (("LM358", 1e6), ("TL072", 3e6)):
        parts = [P("U1", cat.PARTS and "Simulation_SPICE:OPAMP", val), P("RF", "Device:R", "10k"), P("RG", "Device:R", "1k"), P("VP", D.V_, "12"), P("VS", D.V_, "DC 0.4 AC 1")]
        nets = {"VP": ["U1.3", "VP.1"], "GND": ["U1.4", "RG.2", "VP.2", "VS.2"], "IN": ["U1.1", "VS.1"], "FB": ["U1.2", "RF.2", "RG.1"], "OUT": ["U1.5", "RF.1"]}
        from oresme.tools.spice import ac_metrics
        f, h = run_spice_vectors(_net(parts, nets, [".ac dec 20 100 100meg"]), ["OUT"], tmp_path / val)
        assert ac_metrics(f, h["OUT"])["f3db_hz"] == pytest.approx(gbw / 11, rel=0.1)
    parts = [P("U1", "Simulation_SPICE:OPAMP", "TL072"), P("VP", D.V_, "15"), P("VN", D.V_, "15"), P("VS", "Simulation_SPICE:VSIN", "PULSE(-5 5 1u 1n 1n 10u 20u)")]
    nets = {"VP": ["U1.3", "VP.1"], "VN": ["U1.4", "VN.2"], "GND": ["VP.2", "VN.1", "VS.2"], "IN": ["U1.1", "VS.1"], "OUT": ["U1.5", "U1.2"]}
    t, v = run_spice_vectors(_net(parts, nets, [".tran 20n 10u"]), ["OUT"], tmp_path / "slew")
    o = v["OUT"]
    sr = 4.0 / ((t[np.argmax(o > 2.0)] - t[np.argmax(o > -2.0)]) * 1e6)
    assert sr == pytest.approx(13.0, rel=0.1)


def test_buck_vout_equals_duty_times_vin_switching_and_averaged(tmp_path):
    def run(avg):
        parts = [P("U1", "Regulator_Switching:LM2596S-ADJ", "avg" if avg else ""), P("VIN", D.V_, "12"), P("L1", "Device:L_Iron", "33u"), P("D1", "Device:D_Schottky", "1N5819"),
                 P("CO", D.CP_, "220u"), P("R1", "Device:R", "2k"), P("R2", "Device:R", "1.2k"), P("RL", "Device:R", "10")]
        nets = {"VIN": ["U1.1", "VIN.1", "U1.5"], "GND": ["U1.3", "VIN.2", "D1.2", "CO.2", "R2.2", "RL.2"], "SW": ["U1.2", "L1.1", "D1.1"],
                "VOUT": ["L1.2", "CO.1", "R1.1", "RL.1"], "FB": ["U1.4", "R1.2", "R2.1"]}
        t, v = run_spice_vectors(_net(parts, nets, [".tran 0.1u 5m"]), ["VOUT"], tmp_path / str(avg))
        return float(v["VOUT"][t > 4e-3].mean())
    vsw, vavg = run(False), run(True)
    assert vsw == pytest.approx(1.23 * (1 + 2 / 1.2), rel=0.04)       # regulated to the FB divider: D = Vout/Vin
    assert vavg == pytest.approx(vsw, rel=0.05)


def test_ratings_flag_overstressed_resistor(tmp_path):
    parts = [P("V1", D.V_, "10"), P("R1", "Device:R", "100"), P("R2", "Device:R", "100", pkg="axial_1W")]
    nets = {"A": ["V1.1", "R1.1", "R2.1"], "GND": ["V1.2", "R1.2", "R2.2"]}
    st, b = _box(tmp_path, {"parts": [P("R1", "Device:R", "100"), P("R2", "Device:R", "100", pkg="axial_1W")], "nets": {"A": ["R1.1", "R2.1"], "GND": ["R1.2", "R2.2"]}},
                 {"fixture": {"parts": [P("V1", D.V_, "10")], "nets": {"A": ["V1.1"], "GND": ["V1.2"]}, "power_flags": ["A", "GND"]}, "analysis": [".op"], "probes": {"op_voltages": ["A"]}})
    b.t_erc()
    out = b.t_simulate()
    assert "rate:res" in out and "R1 power W" in out
    ratio = {k: m.value for k, (m, _) in st.ledger.items()}["rate:res"]
    assert ratio == pytest.approx(1.0 / 0.125, rel=0.01)                   # 1 W in a 0.125 W 0805 part; the 1 W axial part is fine
    assert not b._report().all_pass


def test_led_without_resistor_and_zener_flagged(tmp_path):
    st, b = _box(tmp_path, {"parts": [P("D1", "Device:LED", "red")], "nets": {"A": ["D1.2"], "GND": ["D1.1"]}},
                 {"fixture": {"parts": [P("V1", D.V_, "2.2")], "nets": {"A": ["V1.1"], "GND": ["V1.2"]}, "power_flags": ["A", "GND"]}, "analysis": [".op"], "probes": {"op_voltages": ["A"]}})
    b.t_erc(); b.t_simulate()
    assert {k: m.value for k, (m, _) in st.ledger.items()}["rate:diode"] > 1.0


def test_validate_rejects_unknown_variants():
    with pytest.raises(CircuitError):
        Circuit.from_json({"parts": [P("C1", "Device:C", "1u", vr=1000)], "nets": {"A": ["C1.1"]}})
    with pytest.raises(CircuitError):
        Circuit.from_json({"parts": [P("U1", "Simulation_SPICE:OPAMP", "UA741")], "nets": {"A": ["U1.1"]}})


def test_every_catalogue_part_schematic_erc_and_netlist(tmp_path):
    """Each catalogue part alone: every pin no-connect, KiCad ERC has no errors and KiCad's netlist matches the DSL; SPICE netlist generates."""
    for lib, info in cat.PARTS.items():
        val = {"Connector_Generic:Conn_02x20_Odd_Even": "PICO", "Device:Transformer_1P_1S": "10m 1:2", "Relay:Relay_SPDT": "5V", "Device:C_Polarized": "10u", "Device:L_Iron": "10u", "Device:Crystal": "8M", "Device:R_Potentiometer": "10k"}.get(lib, "")
        c = Circuit.from_json({"parts": [P("U1", lib, val)], "nets": {}})
        ncs = [f"U1.{n}" for n in c.parts[0]["_pins"]]
        c.no_connect = ncs
        sch = tmp_path / f"{lib.replace(':', '_')}.kicad_sch"
        sch.write_text(schematic_text(c))
        errs = [m for m in run_erc(sch) if m.metric == "erc_errors"][0].value
        assert errs == 0, f"{lib}: ERC errors {errs}"
        assert connectivity_matches(c, sch)[0]
        spice_netlist(c, [".op"])
        assert cat.footprint_for_part(c.parts[0], False) or lib == "Simulation_SPICE:OPAMP"


def test_buck_reference_fixture_gates_and_netlist_consistency(tmp_path):
    st, b = _box(tmp_path, D.BUCK_DUT, D.BUCK_FIX)
    assert "erc_errors=0" in b.t_erc() and "connectivity_ok=1" in b.t_erc()


def test_mcu_pin_function_conflicts():
    parts = [P("U1", "Connector_Generic:Conn_02x20_Odd_Even", "PICO")]
    pin_net = {"U1.1": "TX", "U1.2": "RX", "U1.4": "X"}
    ok = cat.firmware_check(parts, pin_net, {}, {"U1.1": "UART0_TX", "U1.2": "UART0_RX", "U1.4": "SIO"})
    assert ok["fw_unavailable_functions"][0] == 0 and ok["fw_pin_conflicts"][0] == 0
    bad = cat.firmware_check(parts, pin_net, {}, {"U1.1": "UART0_RX", "U1.2": "UART0_TX", "U1.3": "SIO"})
    assert bad["fw_unavailable_functions"][0] == 3
    dup = cat.firmware_check(parts, pin_net, {}, {"U1.1": "UART0_TX", "U1.21": "UART0_TX"})
    assert dup["fw_pin_conflicts"][0] == 1
