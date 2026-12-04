import math

import pytest

from oresme.tools.spice import SpiceError, run_spice, run_spice_vectors

RC = """RC low-pass
V1 in 0 dc 0 ac 1
R1 in out 1k
C1 out 0 159.155n
.ac dec 100 10 1meg
"""


def test_rc_cutoff_from_vectors(tmp_path):
    import numpy as np

    f, v = run_spice_vectors(RC, ["out"], tmp_path)
    mag = np.abs(v["out"])
    fc = float(np.interp(1 / math.sqrt(2), mag[::-1], f[::-1]))
    assert fc == pytest.approx(1 / (2 * math.pi * 1e3 * 159.155e-9), rel=0.02)


def test_bad_netlist_raises(tmp_path):
    with pytest.raises(SpiceError):
        run_spice("garbage\nR1 a\n.tran 1u 1m\n", tmp_path)


def test_meas_path_on_transient(tmp_path):
    net = "divider\nV1 in 0 dc 10\nR1 in mid 1k\nR2 mid 0 3k\n.tran 1u 10u\n.meas tran vmid find v(mid) at=5u\n"
    m = {x.metric: x for x in run_spice(net, tmp_path)}
    assert m["vmid"].value == pytest.approx(7.5, rel=1e-3)
    assert m["vmid"].evidence.value == "simulated"
