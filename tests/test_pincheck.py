"""Datasheet-table pin/constraint checker (tools/pincheck.py): control circuits must be flagged with specific messages, golden circuits must be clean."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
import power_defs as D  # noqa: E402

from oresme.tools import pincheck as pc  # noqa: E402

P = D.P
V, R, C, CP = D.V_, D.R_, D.C_, D.CP_


def msgs(parts, nets, sev=None, fixture=None):
    r = pc.check(parts, nets, fixture)
    return [f.text() for f in r["findings"] if sev in (None, f.sev)], r


def test_at_least_15_parts_covered():
    names = {f["name"] for f in pc.FAMILIES.values()}
    assert len(names) >= 15, sorted(names)
    assert all(f["rules"] for f in pc.FAMILIES.values())


def test_golden_circuits_clean():
    for dut, fx in ((D.BUCK_DUT, D.BUCK_FIX), (D.LDO_DUT, D.LDO_FIX), (D.ADC_DUT, getattr(D, "ADC_FIX", None))):
        r = pc.check(dut["parts"], dut["nets"], (fx or {}).get("fixture"), dut.get("power_flags", []))
        assert r["errors"] == 0, [f.text() for f in r["findings"]]


def _555(rst_net):
    parts = [P("U1", "Timer:NE555P"), P("R1", R, "1k"), P("C1", C, "100n"), P("C2", C, "10n"), P("C3", C, "100n"), P("VCC", V, "5")]
    nets = {"VCC": ["U1.8", "R1.1", "C3.1", "VCC.1"] + (["U1.4"] if rst_net else []), "TH": ["U1.6", "U1.2", "R1.2", "C1.1"], "GND": ["U1.1", "C1.2", "C2.2", "C3.2", "VCC.2"],
            "CT": ["U1.5", "C2.1"]}
    return parts, nets


def test_555_reset_floating_flagged_and_golden_passes():
    ok, r = msgs(*_555(True))
    assert r["errors"] == 0, ok
    bad, r = msgs(*_555(False), sev="error")
    assert any("pin 4" in m and "RESET" in m for m in bad)
    assert all("UNVERIFIED" in m for m in bad)


def test_555_over_abs_max_supply():
    parts, nets = _555(True)
    parts[-1] = P("VCC", V, "24")
    bad, _ = msgs(parts, nets, "error")
    assert any("24 V" in m and "absolute maximum" in m for m in bad)


def test_buck_missing_catch_diode_and_inductor():
    d = D.BUCK_DUT
    parts = [p for p in d["parts"] if p["ref"] not in ("D1", "L1")]
    nets = {n: [x for x in pins if not x.startswith(("D1.", "L1."))] for n, pins in d["nets"].items()}
    bad, _ = msgs(parts, nets, "error")
    assert any("catch" in m for m in bad) and any("inductor" in m for m in bad)


def test_lm317_needs_program_resistor_and_adj():
    parts = [P("U1", "Regulator_Linear:LM317_TO-220"), P("CI", C, "100n"), P("CO", C, "1u"), P("V1", V, "12")]
    nets = {"IN": ["U1.3", "CI.1", "V1.1"], "OUT": ["U1.2", "CO.1"], "GND": ["CI.2", "CO.2", "V1.2"]}
    bad, _ = msgs(parts, nets, "error")
    assert any("pin 1" in m and "ADJUST" in m for m in bad) and any("program resistor" in m for m in bad)


def test_ldo_enable_floating_and_missing_caps():
    parts = [P("U1", "Regulator_Linear:MIC5219-3.3YM5"), P("V1", V, "5")]
    nets = {"IN": ["U1.1", "V1.1"], "GND": ["U1.2", "V1.2"], "OUT": ["U1.5", "R9.1"]}
    parts.append(P("R9", R, "1k"))
    nets["GND"].append("R9.2")
    r = pc.check(parts, nets)
    t = [f.text() for f in r["findings"]]
    assert any("pin 3" in m and "ENABLE" in m and m.startswith("[ERROR]") for m in t)
    assert sum("uF to GND" in m for m in t) == 2 and r["warnings"] >= 2


def test_cmos_input_floating_and_abs_max():
    parts = [P("U1", "74xGxx:74LVC1G08"), P("V1", V, "7")]
    nets = {"VCC": ["U1.5", "V1.1"], "GND": ["U1.3", "V1.2"], "A": ["U1.1", "V1.1"], "Y": ["U1.4", "V1.1"]}
    nets["VCC"] = ["U1.5", "V1.1"]
    nets = {"VCC": ["U1.5", "V1.1"], "GND": ["U1.3", "V1.2"], "Y": ["U1.4"], "A": ["U1.1"]}
    bad, _ = msgs(parts, nets, "error")
    assert any("pin 2" in m and "floating" in m for m in bad)              # B unconnected
    assert any("7 V" in m and "absolute maximum" in m for m in bad)


def test_open_collector_comparator_needs_pullup():
    def circ(pull):
        parts = [P("U1", "Simulation_SPICE:OPAMP", "LM393"), P("V1", V, "5"), P("V2", V, "1"), P("V3", V, "2"), P("C1", C, "100n")]
        nets = {"VCC": ["U1.3", "V1.1", "C1.1"], "GND": ["U1.4", "V1.2", "V2.2", "V3.2", "C1.2"], "A": ["U1.1", "V2.1"], "B": ["U1.2", "V3.1"], "OUT": ["U1.5"]}
        if pull:
            parts.append(P("R1", R, "10k"))
            nets["OUT"].append("R1.1")
            nets["VCC"].append("R1.2")
        return parts, nets
    assert pc.check(*circ(True))["errors"] == 0
    assert any("pull-up" in f.msg for f in pc.check(*circ(False))["findings"] if f.sev == "error")


def test_mosfet_gate_floating_and_vgs():
    parts = [P("Q1", "Transistor_FET:2N7002", "2N7002"), P("V1", V, "30")]
    nets = {"G": ["Q1.1"], "GND": ["Q1.2", "V1.2"], "D": ["Q1.3", "V1.1"]}
    bad, _ = msgs(parts, nets, "error")
    assert any("GATE" in m and "not connected" in m for m in bad)
    parts.append(P("V2", V, "30"))
    nets = {"G": ["Q1.1", "V2.1"], "GND": ["Q1.2", "V1.2", "V2.2"], "D": ["Q1.3", "V1.1"]}
    bad, _ = msgs(parts, nets, "error")
    assert any("30 V above" in m and "Vgs" in m for m in bad)


def test_relay_flyback_led_polarized_i2c():
    parts = [P("K1", "Relay:Relay_SPDT"), P("V1", V, "5")]
    nets = {"P": ["K1.A1", "V1.1"], "N": ["K1.A2", "V1.2"]}
    assert any("flyback" in f.msg for f in pc.check(parts, nets)["findings"])
    parts.append(P("D1", "Device:D", "1N4148"))
    nets["P"].append("D1.1"); nets["N"].append("D1.2")
    assert not any("flyback" in f.msg for f in pc.check(parts, nets)["findings"])
    led = pc.check([P("D1", "Device:LED", "red"), P("V1", V, "5")], {"A": ["D1.2", "V1.1"], "GND": ["D1.1", "V1.2"]})
    assert any("no series resistor" in f.msg for f in led["findings"] if f.sev == "error")
    cp = pc.check([P("C1", CP, "100u", vr=10), P("V1", V, "5")], {"A": ["C1.2", "V1.1"], "GND": ["C1.1", "V1.2"]})
    assert any("reverse-biased" in f.msg for f in cp["findings"])
    dac = [P("U1", "Analog_DAC:MCP4725xxx-xCH"), P("V1", V, "3.3")]
    r = pc.check(dac, {"VDD": ["U1.3", "V1.1"], "GND": ["U1.2", "V1.2"], "SDA": ["U1.4"], "SCL": ["U1.5"], "A0": ["U1.6", "V1.2"]})
    assert sum("pull-up" in f.msg for f in r["findings"]) == 2


def test_pin_metrics_and_unknown_voltage_is_skipped_not_passed():
    ms = pc.pin_metrics(*_555(False))
    assert ms["pin_errors"][0] >= 1 and "RESET" in ms["pin_errors"][1]
    parts, nets = _555(True)
    nets["VCC"] = [x for x in nets["VCC"] if not x.startswith("VCC.")]
    parts = [p for p in parts if p["ref"] != "VCC"]
    ms = pc.pin_metrics(parts, nets)
    assert ms["pin_rules_skipped"][0] >= 1          # no source -> voltage rules are reported skipped


def test_pico_gpio_over_voltage_and_unpowered():
    pico = [P("U1", "Connector_Generic:Conn_02x20_Odd_Even", "PICO"), P("V1", V, "5")]
    r = pc.check(pico, {"G": ["U1.1", "V1.1"], "GND": ["V1.2"]})
    t = [f.msg for f in r["findings"]]
    assert any("5 V" in m and "GPIO" in m for m in t) and any("unpowered" in m for m in t) and any("no GND pin" in m for m in t)
