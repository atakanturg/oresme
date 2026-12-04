"""Power/analog analyses and the chip-level lab tasks (references must pass their own spec + gates)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
import power_defs as D  # noqa: E402

from oresme.harness.rules import gate_requirements  # noqa: E402
from oresme.harness.spec import spec_from_dict  # noqa: E402
from oresme.harness.validation import validate  # noqa: E402
from oresme.tools import power  # noqa: E402
from oresme.tools.pcb import ipc2221_width_mm  # noqa: E402

from test_parts import _box  # noqa: E402

LAB = Path(__file__).resolve().parents[1] / "lab"


def test_thd_and_loop_margin_numpy():
    t = np.linspace(0, 0.01, 200001)
    v = np.sin(2 * np.pi * 1000 * t) + 0.01 * np.sin(2 * np.pi * 3000 * t)
    assert power.thd_percent(t, v, 1000, (0, 0.01))["thd:thd_pct"] == pytest.approx(1.0, rel=0.03)
    f = np.logspace(0, 7, 2000)
    m = power.loop_margins(f, 1e3 / ((1 + 1j * f / 100) * (1 + 1j * f / 2e5)))
    assert m["stab:phase_margin_deg"] == pytest.approx(65.6, abs=1.0)


def test_supply_metrics_efficiency():
    t = np.linspace(0, 1e-3, 1001)
    m = power.supply_metrics(t, 3.3 + 0.01 * np.sin(2e5 * t), 5 + 0 * t, 0.25 + 0 * t, 0.3 + 0 * t, (0, 1e-3))
    assert m["pwr:efficiency_pct"] == pytest.approx(100 * 3.3 * 0.3 / 1.25, rel=0.01)


def test_ipc2221_width():
    assert ipc2221_width_mm(0.875) == pytest.approx(0.25, rel=0.05)      # 0.25 mm trace carries ~0.9 A at 10 C rise (1 oz external)
    assert ipc2221_width_mm(3.0) == pytest.approx(1.37, rel=0.05)


@pytest.mark.parametrize("cl,lo,hi", [("100p", 55, 95), ("10n", 0, 25)])
def test_opamp_phase_margin_with_loop_break(tmp_path, cl, lo, hi):
    dut = {"parts": [D.P("U1", D.OA_, "TL072"), D.P("CL", D.C_, cl), D.P("RO", D.R_, "10")],
           "nets": {"IN": ["U1.1"], "FB": ["U1.2", "RO.1"], "OUTI": ["U1.5", "RO.2", "CL.1"], "VP": ["U1.3"], "VN": ["U1.4"], "GND": ["CL.2"]}}
    # follower: FB net holds the inverting input; OUT net = U1.5; use direct feedback net
    dut["nets"] = {"IN": ["U1.1"], "OUT": ["U1.5", "U1.2", "CL.1"], "VP": ["U1.3"], "VN": ["U1.4"], "GND": ["CL.2"]}
    dut["parts"] = dut["parts"][:2]
    fix = {"fixture": {"parts": [D.P("VPS", D.V_, "15"), D.P("VNS", D.V_, "15"), D.P("VS", D.V_, "0")],
                       "nets": {"VP": ["VPS.1"], "GND": ["VPS.2", "VNS.1", "VS.2"], "VN": ["VNS.2"], "IN": ["VS.1"]}, "power_flags": ["VP", "VN", "GND", "IN"]},
           "analysis": [".op"], "probes": {"op_voltages": ["OUT"], "stab": {"net": "OUT", "downstream": ["U1.2"], "f1": 10, "f2": 1e8}}}
    st, b = _box(tmp_path, dut, fix)
    b.t_erc(); b.t_simulate()
    v = {k: m.value for k, (m, _) in st.ledger.items()}
    assert lo < v["stab:phase_margin_deg"] < hi        # TL072 follower: ~70 deg unloaded, a 10 nF load behind its 80 ohm Rout erodes it


def _task(tid):
    return json.loads((LAB / "tasks" / tid / "task.json").read_text())["spec"]


@pytest.mark.parametrize("tid,dut,tools,extra", [
    ("buck-5v-3v3-v1", D.BUCK_DUT, ["t_simulate", "t_monte_carlo"], {}),
    ("ldo-filtered-supply-v1", D.LDO_DUT, ["t_simulate", "t_temp_sweep"], {}),
    ("instrumentation-amp-v1", D.INAMP_DUT, ["t_simulate", "t_worst_case"], {}),
    ("adc-driver-v1", D.ADC_DUT, ["t_simulate"], {})])
def test_power_lab_reference_passes_spec_and_gates(tmp_path, tid, dut, tools, extra):
    spec = _task(tid)
    sp = spec_from_dict(spec)
    from oresme.agent.etools import ElecBox
    from oresme.agent.state import DesignState
    from oresme.calc.materials import get_material
    from oresme.harness.history import ProjectHistory
    st = DesignState(sp, get_material("PLA"), tmp_path)
    b = ElecBox(st, ProjectHistory(tmp_path))
    st.script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    b.t_erc()
    for t in tools:
        getattr(b, t)()
    ms = st.current_measurements()
    have = {m.metric for m in ms}
    rep = validate(sp.requirements + [r for r in gate_requirements(sp) if r.metric in have], ms)
    assert rep.all_pass, [(f.requirement.id, f.status) for f in rep.failures()]


def test_buck_overstress_fails_gate(tmp_path):
    """Same buck with a 1 A, 1N4148-class catch diode: simulates fine but the ratings gate fails."""
    dut = json.loads(json.dumps(D.BUCK_DUT))
    [p.update(value="1N4148") for p in dut["parts"] if p["ref"] == "D1"]
    st, b = _box(tmp_path, dut, D.BUCK_FIX)
    b.t_erc(); b.t_simulate()
    v = {k: m.value for k, (m, _) in st.ledger.items()}
    assert v["rate:diode"] > 1.0 or v["rate:diode"] == 99.0
    assert not b._report().all_pass


def test_layout_widens_power_nets_and_exports(tmp_path):
    from oresme.tools.circuit import Circuit
    from oresme.tools.pcb import build_pcb, export_manufacturing, layout_checks
    st, b = _box(tmp_path, D.BUCK_DUT, D.BUCK_FIX)
    c, _a, _p = b._load()
    info = build_pcb(c, tmp_path / "b.kicad_pcb", tht=True, net_currents=D.BUCK_FIX["net_currents"])
    assert info["routed"], info["failed_nets"]
    assert info["widths"]["VIN"] >= ipc2221_width_mm(1.0) > 0.25
    m = {x.metric: x.value for x in layout_checks(c, info, D.BUCK_FIX["net_currents"])}
    assert m["trace_width_short_count"] == 0
    r = export_manufacturing(tmp_path / "b.kicad_pcb", tmp_path / "out")
    assert isinstance(r["gerbers"], str)
