import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
from functional_circuits import author


def test_functional_circuit_references_and_negative_controls():
    rows = author(write=True)
    assert len(rows) == 2
    assert all(row["reference_pass"] and row["negative_control_fails"] for row in rows)
    tx = rows[0]["metrics"]
    assert 2.8 <= tx["sim:sense_12ma"] <= 3.2
    assert 0.019 <= tx["sim:loop_20ma"] <= 0.0215
    hb = rows[1]["metrics"]
    assert hb["sim:fwd1"] >= 10 and hb["sim:fwd2"] <= 1
    assert hb["sim:rev1"] <= 1 and hb["sim:rev2"] >= 10
