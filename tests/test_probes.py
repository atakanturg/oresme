"""Requirement-derived geometry probes (tools/probes.py): derivation from text, control designs that must fail, correct designs that pass."""
from pathlib import Path

import pytest

from oresme.harness import cases as C
from oresme.harness.requirements import Requirement
from oresme.harness.spec import METRICS, spec_from_dict
from oresme.harness.validation import validate
from oresme.tools.cad import run_cad_script
from oresme.tools.probes import derive, probe_measurements

PLATE = "from build123d import *\nresult = Box(60,40,6)\n"
HOLES = ("from build123d import *\nresult = Box(60,40,6)\n"
         "for x,y in ((5,5),(55,5),(5,35),(55,35)):\n    result = result - Pos(x-30,y-20,0)*Cylinder(1.7,6)\n")
OFFSET = HOLES.replace("(55,35)", "(50,35)")
WRONG_D = HOLES.replace("1.7", "2.5")
THIN = ("from build123d import *\nresult = Box(60,40,6) - Pos(0,0,1.5)*Box(50,30,6)\n")      # floor 1.5 mm at the bottom, walls 5 mm
BOSS = "from build123d import *\nresult = Box(60,40,6) + Pos(10-30,10-20,6)*Cylinder(3,5)\n"


def _run(tmp_path, script, texts, fixtures=None):
    entries = derive(texts)
    probes = [e["case"] for e in entries]
    res = run_cad_script(script, tmp_path / "b", fixtures=fixtures)
    ms = res.measurements + probe_measurements(res.step_path, probes, fixtures)
    reqs = [Requirement(f"R{i}", r["text"], r["metric"], r["comparator"], r["target"]) for i, e in enumerate(entries) for r in e["reqs"]]
    rep = validate(reqs, ms)
    return entries, {f.requirement.text: f.status for f in rep.findings}, {m.metric: m.value for m in ms}


def test_derive_forms():
    t = ("Make a plate with a 3.4 mm hole at (5, 5). Four M3 holes. Walls at least 2 mm thick. It must fit within 100 x 60 x 20 mm. "
         "Keep 5 mm clearance to the battery. Symmetric about the xz plane. Mounting holes match the pcb. A 6 mm diameter boss at x=10, y=10.")
    ks = sorted(e["case"]["kind"] for e in derive(t))
    assert ks == sorted(["hole", "hole_count", "wall_min", "bbox", "clearance", "symmetry", "mount_pattern", "boss"])
    m3 = next(e for e in derive(t) if e["case"]["kind"] == "hole_count")
    assert m3["provenance"] == "domain_default" and "UNVERIFIED" in m3["basis"]      # ISO 273 value is labelled, not presented as sourced
    assert derive("make it look nice") == []


def test_metrics_registered():
    assert "probe_ok" in METRICS and "probe_value" in METRICS


def test_correct_part_passes(tmp_path):
    ents, st, _ = _run(tmp_path, HOLES, "Plate with four 3.4 mm holes. A 3.4 mm hole at (5, 5). A 3.4 mm hole at (55, 35). Walls at least 2 mm thick. Fits within 70 x 50 x 10 mm.")
    assert len(ents) == 5 and all(v == "pass" for v in st.values()), st


@pytest.mark.parametrize("script,expect_fail", [(OFFSET, "hole at (55, 35)"), (WRONG_D, "hole at (5, 5)")])
def test_wrong_holes_fail(tmp_path, script, expect_fail):
    _, st, _ = _run(tmp_path, script, "A 3.4 mm hole at (5, 5). A 3.4 mm hole at (55, 35).")
    failed = [t for t, v in st.items() if v != "pass"]
    assert any(expect_fail in t for t in failed), st


def test_hole_count_and_wall_and_bbox_fail(tmp_path):
    _, st, vals = _run(tmp_path, THIN, "Four 3.4 mm holes. Walls at least 2 mm thick. Must fit within 50 x 30 x 5 mm.")
    assert all(v != "pass" for v in st.values()), st
    assert any(k.startswith("probe_value@") and abs(v - 1.5) < 0.2 for k, v in vals.items())      # the 1.5 mm floor is found


def test_boss_and_missing_boss(tmp_path):
    t = "A 6 mm diameter boss at x=10, y=10."
    _, st, _ = _run(tmp_path, BOSS, t)
    assert list(st.values()) == ["pass"]
    _, st2, _ = _run(tmp_path / "n", PLATE, t)
    assert list(st2.values()) != ["pass"]


def test_symmetry(tmp_path):
    _, st, _ = _run(tmp_path, HOLES, "Symmetric about the yz plane.")
    assert list(st.values()) == ["pass"]
    _, st2, _ = _run(tmp_path / "n", BOSS, "Symmetric about the yz plane.")
    assert list(st2.values()) != ["pass"]


def test_fixture_clearance_and_mount_pattern(tmp_path):
    fixt = tmp_path / "pcb.step"
    run_cad_script("from build123d import *\nresult = Box(50,30,2) - Pos(-20,-10,0)*Cylinder(1.6,2) - Pos(20,10,0)*Cylinder(1.6,2)\n", tmp_path / "f")
    import shutil
    shutil.copy(tmp_path / "f" / "design.step", fixt)
    fx = [{"name": "pcb", "step": str(fixt), "pos": [0, 0, 12]}]
    good = ("from build123d import *\nresult = Box(60,40,6) - Pos(10-30+30-30,20-10-20+10,0)*Cylinder(0,0)\n" if False else
            "from build123d import *\nresult = Box(60,40,6)\nfor x,y in ((10,10),(50,30)):\n    result = result - Pos(x-30,y-20,0)*Cylinder(1.8,6)\n")
    t = "Mounting holes match the pcb. Keep 5 mm clearance to the pcb."
    _, st, vals = _run(tmp_path / "g", good, t, fx)
    assert all(v == "pass" for v in st.values()), (st, vals)
    shifted = good.replace("(10,10)", "(14,10)")
    _, st2, _ = _run(tmp_path / "s", shifted, t, fx)
    assert any("mounting" in k and v != "pass" for k, v in st2.items())
    _, st3, _ = _run(tmp_path / "c", good, "Keep 9 mm clearance to the pcb.", fx)      # pcb floats 3 mm above the plate top (z 12-1=11 vs 3): gap 8
    assert list(st3.values()) != ["pass"]


def test_synthesis_registers_probes_in_spec():
    warn = []
    defaults = {"objects": {}, "triggers": []}
    res = C.synthesize("A bracket with a 3.4 mm hole at (5, 5). Walls at least 2 mm.", [], defaults, warn)
    ents, manual, w = C.validate_entries(res["entries"], res["spec_fields"])
    pe = [e for e in ents if e["kind"] == "probes"]
    assert len(pe) == 2 and all(e["reqs"] for e in pe), (manual, w)
    spec = spec_from_dict({"objective": "x", "requirements": []})
    n = C.apply_to_spec(spec, ents)
    assert n >= 2 and len(spec.probes) == 2
    assert all(r.metric.startswith("probe_ok@") for r in spec.requirements)
