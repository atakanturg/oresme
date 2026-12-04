from oresme.tools.tendon_check import check_tendon_hand, spool_takeup_mm


def test_takeup_formula():
    assert abs(spool_takeup_mm(10, 180) - 31.4159) < 1e-3


def test_old_spool_fails_new_passes():
    need = {"index": -28.2, "middle": -28.85}
    assert not check_tendon_hand(8.5, need)["ok"]          # pre-review hand: 26.7 mm < 28.8 mm grasp need
    assert check_tendon_hand(12.0, need)["ok"]


def test_missing_features_reported():
    r = check_tendon_hand(12.0, {"i": -20}, has_return=False, has_palm_pad=False)
    assert not r["ok"] and len(r["issues"]) == 2
