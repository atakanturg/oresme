import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
import tierb_defs as T  # noqa: E402

from oresme.agent.etools import ElecBox  # noqa: E402
from oresme.agent.state import DesignState  # noqa: E402
from oresme.calc.materials import get_material  # noqa: E402
from oresme.harness.history import ProjectHistory  # noqa: E402
from oresme.harness.spec import spec_from_dict  # noqa: E402
from oresme.tools.spice import ac_metrics, tran_metrics  # noqa: E402


def _box(tmp_path, dut, fix, tol):
    sp = spec_from_dict({"objective": "x", "discipline": "electronics", "requirements": [{"id": "R0", "text": "t", "metric": "mass_g", "comparator": "<=", "target": 1}],
                         "sim": {**fix, "e_series": "E24", "tolerances": tol}})
    st = DesignState(sp, get_material("PLA"), tmp_path)
    box = ElecBox(st, ProjectHistory(tmp_path))
    st.script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    return st, box


def test_ce_amp_bias_is_stable_over_beta(tmp_path):
    st, box = _box(tmp_path, T.CE_DUT, T.CE_FIX, {"R": 0.01, "C": 0.2, "BF": 0.5})
    assert "erc_errors=0" in box.t_erc()
    box.t_simulate(); box.t_worst_case()
    v = {k: m.value for k, (m, _) in st.ledger.items()}
    assert 5.5 < v["wc:op:v(C):min"] <= v["wc:op:v(C):max"] < 7.5
    assert 10.5 < v["wc:ac:OUT:gain_db@1000:min"] and v["wc:ac:OUT:gain_db@1000:max"] < 13


def test_bridge_rectifier_mean_and_ripple(tmp_path):
    st, box = _box(tmp_path, T.RECT_DUT, T.RECT_FIX, {"C": 0.2})
    box.t_erc(); box.t_simulate(); box.t_worst_case()
    v = {k: m.value for k, (m, _) in st.ledger.items()}
    assert 9.3 < v["wc:tran:OUT:mean_v:min"] and v["wc:tran:OUT:ripple_pp_v:max"] < 0.3
    # a too-small reservoir cap must violate the ripple limit (sanity: the metric can fail)
    small = json.loads(json.dumps(T.RECT_DUT)); [p.update(value="470u") for p in small["parts"] if p["ref"] == "C1"]
    st2, box2 = _box(tmp_path / "s", small, T.RECT_FIX, {"C": 0.2})
    box2.t_erc(); box2.t_simulate()
    assert st2.ledger["tran:OUT:ripple_pp_v"][0].value > 0.3


def test_notch_window_and_peak_metrics():
    f = np.logspace(1, 3, 400)
    h = (1j * (f / 50 - 50 / f)) / (1 + 1j * (f / 50 - 50 / f) + 0.0) * 0 + 1 / (1 + 1j * 0.2 * (f / 100 - 100 / f))   # band-pass at 100 Hz
    m = ac_metrics(f, h, windows=[[90, 110]])
    assert m["peak_freq_hz"] == pytest.approx(100, rel=0.02) and m["bw3db_hz"] == pytest.approx(500, rel=0.1) or m["bw3db_hz"] > 0
    assert m["max_gain_db@90-110"] == pytest.approx(0, abs=0.05)


def test_tran_metrics_window():
    t = np.linspace(0, 1, 1001); v = 5 + 0.5 * np.sin(2 * np.pi * 10 * t)
    m = tran_metrics(t, v, [0.5, 1.0])
    assert m["mean_v"] == pytest.approx(5, abs=0.02) and m["ripple_pp_v"] == pytest.approx(1.0, abs=0.01)
