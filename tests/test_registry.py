import json

from oresme import registry
from oresme.app import doctor


def good(**kw):
    m = {"schema": 1, "id": "demo-arm", "title": "Demo arm", "author": "a", "license": "CC-BY-4.0", "evidence_class": "simulated",
         "harness_version": "0.0.1", "harness_hash": "abc1234", "gates_passed": ["geometry", "simulation"],
         "unproven": ["fatigue life"], "built": False, "measured": False}
    m.update(kw)
    return m


def test_valid():
    assert registry.validate(good()) == []


def test_overclaim_rejected():
    assert registry.validate(good(evidence_class="bench-tested"))          # lacks physical-test, built, measured
    assert registry.validate(good(unproven=[]))
    assert registry.validate(good(measured=True))
    assert registry.validate(good(harness_hash="zz"))


def test_gallery(tmp_path):
    r = tmp_path / "reg"
    for n, m in (("a", good()), ("b", good(id="x", evidence_class="bench-tested"))):
        (r / n).mkdir(parents=True)
        (r / n / "manifest.json").write_text(json.dumps(m))
    idx = registry.build_gallery(r, tmp_path / "out")
    t = idx.read_text()
    assert "NOT BUILT" in t and "Rejected manifests" in t and "fatigue life" in t
    assert registry.main(["validate", str(r)]) == 1


def test_doctor_has_new_rows():
    names = [r[0] for r in doctor.run_checks(lambda: [])]
    assert {"python", "PrusaSlicer", "python:mujoco"} <= set(names)
