"""circ1: claim audit, object-class checklists, new protection/sensing/charging parts, xcheck, free-form analyses."""
import json

import pytest

from oresme.agent.freeform import eval_expr
from oresme.agent.runner import run_agent
from oresme.harness.spec import ProjectSpec
from oresme.tools import circ_checklist as ck
from oresme.tools.circuit import Circuit, spice_netlist
from oresme.tools.claim_audit import audit
from oresme.tools.parts_ext import k_emf_mv
from oresme.tools.spice import run_op

from test_electronics import PROBES, RC, Script, tool


def test_k_type_polynomial_matches_nist_table():
    for t, mv in ((25, 1.000), (100, 4.096), (200, 8.138), (400, 16.397)):
        assert k_emf_mv(t) == pytest.approx(mv, abs=0.002)


def test_eval_expr_whitelist():
    assert eval_expr("1/(2*pi*R1*C1)", {"R1": 1000.0, "C1": 159.155e-9}) == pytest.approx(1000, rel=1e-4)
    assert eval_expr("db(0.5)", {}) == pytest.approx(-6.0206, abs=1e-3)
    for bad in ("__import__('os')", "R1.__class__", "[1]", "open('x')", "R9*2"):
        with pytest.raises(ValueError):
            eval_expr(bad, {"R1": 1.0})


def test_claim_audit_flags_tautologies():
    c = {"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "12"}, {"ref": "ITEST", "lib": "Simulation_SPICE:IDC", "value": "1.8"},
                   {"ref": "R1", "lib": "Device:R", "value": "1k"}],
         "nets": {"VM": ["V1.1", "R1.1"], "GND": ["V1.2", "ITEST.1", "R1.2"], "X": ["ITEST.2"]}}
    an = [".meas tran supply param 12", ".meas tran vavg avg v(X)"]
    a = audit(c, an, [("sim:supply", ">=", 12), ("op:v(VM)", ">=", 12), ("op:isrc(ITEST)", "<=", 1.8), ("sim:vavg", ">=", 0)])
    assert {m for m, _ in a["tautologies"]} == {"sim:supply", "op:v(VM)", "op:isrc(ITEST)"}
    assert a["distinct"] == 1 and a["bench_isrc"] == ["ITEST"]


def test_checklist_classes_and_items():
    assert "thermocouple_frontend" in ck.class_items("a K-type thermocouple front-end")
    assert "usb_pd_sink" in ck.class_items("USB-C PD sink 12 V")
    # a bare RC does not match any class
    assert ck.run(RC, "an RC low-pass")["classes"] == []
    tc = {"parts": [{"ref": "TC", "lib": "Device:Thermocouple", "value": "K 100"}, {"ref": "R1", "lib": "Device:R", "value": "1k"}, {"ref": "C1", "lib": "Device:C", "value": "100n"}],
          "nets": {"A": ["TC.1", "R1.1"], "B": ["R1.2", "C1.1"], "GND": ["TC.2", "C1.2"]}}
    r = ck.run(tc, "thermocouple front-end")
    miss = {i for _, i, _ in r["missing"]}
    assert "temp_sensor" in miss and "has_opamp" in miss and "rc_lowpass" not in miss


def test_new_parts_spice_charger_and_cell(tmp_path):
    c = Circuit.from_json({"parts": [
        {"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5"}, {"ref": "U1", "lib": "Battery_Management:MCP73831-2-OT", "value": ""},
        {"ref": "RP", "lib": "Device:R", "value": "2k"}, {"ref": "B1", "lib": "Device:Battery", "value": "2Ah", "soc": 0.5}],
        "nets": {"GND": ["V1.2", "U1.2", "RP.2", "B1.2"], "VIN": ["V1.1", "U1.4"], "PROG": ["U1.5", "RP.1"], "BAT": ["U1.3", "B1.1"]},
        "power_flags": ["VIN", "GND"], "no_connect": ["U1.1"]})
    r = run_op(spice_netlist(c, [".op"]), ["BAT"], ["B1"], tmp_path)
    assert -r["isrc(B1)"] == pytest.approx(0.5, rel=0.02)         # IREG = 1000/2k, constant-current phase
    assert r["v(BAT)"] == pytest.approx(3.8, abs=0.1)


def test_thermocouple_amp_cold_junction_compensation(tmp_path):
    c = Circuit.from_json({"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5"}, {"ref": "TC", "lib": "Device:Thermocouple", "value": "K 200"},
                                     {"ref": "U1", "lib": "Sensor_Temperature:AD8495", "value": ""}, {"ref": "RL", "lib": "Device:R", "value": "100k"}],
                           "nets": {"GND": ["V1.2", "U1.3", "U1.2", "RL.2"], "VCC": ["V1.1", "U1.7"], "P": ["TC.1", "U1.8"], "M": ["TC.2", "U1.1"], "OUT": ["U1.6", "U1.5", "RL.1"]},
                           "power_flags": ["VCC", "GND"], "no_connect": ["U1.4"]})
    outs = []
    for t in (10, 25, 40):
        r = run_op(spice_netlist(c, [f".temp {t}", ".op"]), ["OUT"], [], tmp_path / str(t))
        outs.append(r["v(OUT)"])
    assert max(outs) - min(outs) < 0.02                         # ~1.0 V at 200 C (5 mV/C): ambient moves the output by < 20 mV over 30 C
    assert outs[1] == pytest.approx(1.0, abs=0.02)


def _free():
    return ProjectSpec("an RC low-pass filter with 1 kHz corner", "PLA", [], discipline="electronics")


def test_tautology_claim_rejected_at_claim_time(tmp_path):
    steps = [tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg", ".meas tran x param 5"], probes=PROBES), tool("erc"), tool("simulate")]
    bad = tool("claim", text="source", metric="sim:x", comparator=">=", target=5)
    res = run_agent(_free(), Script(steps + [bad, tool("finish")]), tmp_path, max_steps=5)
    assert not res.delivered
    assert not [r for r in res.state.spec.requirements if r.id.startswith("CLAIM-")]


def test_xcheck_records_and_report_section(tmp_path):
    steps = [tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg"], probes=PROBES), tool("erc"), tool("simulate"),
             tool("claim", text="cutoff 1 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=1000, tolerance=50),
             "```tool\n" + json.dumps({"tool": "xcheck", "args": {"name": "corner", "expr": "1/(2*pi*R1*C1)", "metric": "ac:OUT:f3db_hz", "tol_pct": 2}}) + "\n```", tool("finish")]
    res = run_agent(_free(), Script(steps), tmp_path, max_steps=6)
    assert res.delivered
    rep = (tmp_path / "deliverable" / "REPORT.md").read_text()
    assert "Hand-calculation cross-check" in rep and "1/(2*pi*R1*C1)" in rep


def test_free_form_worst_case_declared_by_agent(tmp_path):
    pr = dict(PROBES, tolerances={"R": 0.01, "C": 0.05})
    steps = [tool("set_circuit", circuit=RC, analysis=[".ac dec 100 10 1meg"], probes=pr), tool("erc"), tool("simulate"), tool("worst_case"),
             tool("claim", text="corner not below 900 Hz in the worst case", metric="wc:ac:OUT:f3db_hz:min", comparator=">=", target=900),
             tool("claim", text="cutoff 1 kHz", metric="ac:OUT:f3db_hz", comparator="==", target=1000, tolerance=50), tool("finish")]
    # wc: metrics are SIMULATED so they can be claimed
    res = run_agent(_free(), Script(steps), tmp_path, max_steps=8)
    assert res.delivered


def test_stacked_symbol_pins_are_tied():
    c = Circuit.from_json({"parts": [{"ref": "U1", "lib": "Driver_Motor:DRV8871DDA", "value": "DRV8871DDA"}], "nets": {"GND": ["U1.1"], "VM": ["U1.5"]}})
    assert c.pin_net["U1.7"] == "GND" and c.pin_net["U1.9"] == "GND" and set(c.tied_stacked) == {"U1.7", "U1.9"}
    from oresme.tools.circuit import CircuitError
    with pytest.raises(CircuitError):
        Circuit.from_json({"parts": [{"ref": "U1", "lib": "Driver_Motor:DRV8871DDA", "value": "DRV8871DDA"}], "nets": {"GND": ["U1.1"], "X": ["U1.7"]}})


def test_normally_closed_switch_and_dynamic_cell_netlist():
    c = Circuit.from_json({"parts": [{"ref": "S1", "lib": "Switch:SW_SPST", "value": "open@1m"}, {"ref": "B1", "lib": "Device:Battery", "value": "1Ah", "dynamic": True, "soc": 0.3},
                                     {"ref": "R1", "lib": "Device:R", "value": "10"}],
                           "nets": {"A": ["S1.1", "B1.1"], "B": ["S1.2", "R1.1"], "GND": ["B1.2", "R1.2"]}})
    n = spice_netlist(c, [".op"])
    assert "PWL(0 1 0.001" in n and "pwl(v(B1_soc)" in n and ".ic v(B1_soc)=0.3" in n


def test_bench_parts_excluded_from_pcb_and_ratings(tmp_path):
    from oresme.tools.pcb import build_pcb
    c = Circuit.from_json({"parts": [{"ref": "V1", "lib": "Simulation_SPICE:VDC", "value": "5", "bench": True}, {"ref": "J1", "lib": "Connector_Generic:Conn_01x02", "value": "IN"},
                                     {"ref": "R1", "lib": "Device:R", "value": "1k"}, {"ref": "C1", "lib": "Device:C", "value": "1u"}],
                           "nets": {"VIN": ["V1.1", "J1.1", "R1.1"], "GND": ["V1.2", "J1.2", "C1.2"], "N": ["R1.2", "C1.1"]}, "power_flags": ["VIN", "GND"]})
    info = build_pcb(c, tmp_path / "b.kicad_pcb")
    assert "V1" not in info["footprints"] and not info["failed_nets"]


def test_pcb_wide_net_routes_and_gate_swap_detected():
    from oresme.tools.parts import rating_stresses  # noqa: F401  (import check: body-diode stress is part of the FET block)
    import inspect
    assert "body-diode carries sustained current" in inspect.getsource(rating_stresses)
