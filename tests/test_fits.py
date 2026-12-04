import json

import pytest

from oresme.agent.runner import run_agent
from oresme.harness.requirements import Requirement
from oresme.harness.rules import advisories
from oresme.harness.spec import ProjectSpec, spec_from_dict
from oresme.harness.validation import Measurement
from oresme.harness.requirements import Evidence
from oresme.tools import fits, standard_parts as sp
from oresme.tools.stackup import stackup
from tests.test_agent import Script, tool


def test_iso286_published_values():
    f = fits.fit(25, "H7/g6")           # ISO 286 / Machinery's Handbook: hole +21/0, shaft -7/-20
    assert (f.hole_es_um, f.hole_ei_um, f.shaft_es_um, f.shaft_ei_um) == (21, 0, -7, -20)
    assert f.min_clearance_mm == pytest.approx(0.007) and f.max_clearance_mm == pytest.approx(0.041) and f.kind == "clearance"
    k = fits.fit(25, "H7/k6"); assert (k.shaft_es_um, k.shaft_ei_um, k.kind) == (15, 2, "transition")
    p = fits.fit(25, "H7/p6"); assert (p.shaft_es_um, p.shaft_ei_um, p.kind) == (35, 22, "interference")
    h = fits.fit(10, "H7/h6"); assert (h.hole_es_um, h.shaft_ei_um) == (15, -9)
    assert fits.fit(50, "H7/s6").shaft_ei_um == 43 and fits.fit(50, "H7/s6").shaft_es_um == 59
    assert fits.fit(18, "H7/f7").shaft_es_um == -16 and fits.it_um(18, 7) == 18 and fits.it_um(19, 7) == 21   # boundary: 18 is in 10-18
    with pytest.raises(ValueError):
        fits.fit(600, "H7/g6")


def test_print_fit_assumed():
    r = fits.print_fit("slip")
    assert r["evidence"] == "assumed" and r["diametral_clearance_mm"] == 0.25
    assert fits.print_fit("slip", nozzle=0.6)["diametral_clearance_mm"] > r["diametral_clearance_mm"]


def test_stackup_closed_form():
    r = stackup([{"nominal": 10, "tol": 0.1}, {"nominal": 4, "tol": 0.1, "sign": -1}, {"nominal": 3, "plus": 0.2, "minus": 0, "sign": -1}], 2.5, 3.2)
    assert r.wc_min == pytest.approx(10 - .1 - 4 - .1 - 3.2) and r.wc_max == pytest.approx(10 + .1 - 4 + .1 - 3)
    assert r.mean == pytest.approx(10 - 4 - 3.1)
    sd = ((0.1 / 3) ** 2 * 2 + (0.1 / 3) ** 2) ** 0.5
    assert r.sigma == pytest.approx(sd) and r.rss_hi == pytest.approx(r.mean + 3 * sd)
    assert r.mc_sigma == pytest.approx(sd, rel=0.02) and r.mc_mean == pytest.approx(r.mean, abs=0.002)
    assert stackup([{"nominal": 5, "tol": .1}] * 2, 9.8, 10.2).pct_out == stackup([{"nominal": 5, "tol": .1}] * 2, 9.8, 10.2).pct_out  # seeded
    assert stackup([{"nominal": 5, "tol": .1}], 4.9, 5.1).wc_ok is True


def test_standard_parts():
    assert sp.lookup("screw", "M3")["head_d_mm"] == 5.5 and sp.lookup("screw", 5)["hex_key_mm"] == 4
    assert sp.lookup("clearance", "M4")["medium_mm"] == 4.5 and sp.lookup("tap_drill", "M6")["tap_drill_mm"] == 5.0
    assert sp.lookup("nut", "M8")["across_flats_mm"] == 13 and sp.lookup("heat_set", "M3")["evidence"] == "assumed"
    b = sp.lookup("bearing", "608"); assert (b["bore_mm"], b["outer_d_mm"], b["width_mm"]) == (8, 22, 7)
    assert sp.lookup("gt2", 20)["pitch_d_mm"] == pytest.approx(12.732, abs=1e-3)
    assert sp.lookup("nema", "17")["hole_spacing_mm"] == 31.0
    assert sp.hole_advice(3.0) and not sp.hole_advice(3.4) and not sp.hole_advice(2.4)
    s = sp.screw("M3", 10); assert s.is_valid and s.volume > 100
    assert sp.bearing("608").volume == pytest.approx(3.14159265 * (11 ** 2 - 4 ** 2) * 7, rel=1e-3)
    assert sp.nut("M3").is_valid


def test_rule_hole_advice():
    spec = ProjectSpec("x", "PLA", [])
    ms = [Measurement("hole_count", 1, Evidence.CALCULATED, "t"), Measurement("min_hole_diameter_mm", 3.0, Evidence.CALCULATED, "t")]
    assert any("P-STD-1" in a for a in advisories(spec, ms))


def test_fit_tool_records_and_spec_owns(tmp_path):
    spec = spec_from_dict({"objective": "x", "requirements": [
        {"id": "R1", "text": "sliding fit", "metric": "fit_min_clearance_mm", "comparator": ">=", "target": 0},
        {"id": "R2", "text": "end-play", "metric": "stack_wc_min", "comparator": ">=", "target": 0.05},
        {"id": "R3", "text": "end-play", "metric": "stack_wc_max", "comparator": "<=", "target": 0.2}],
        "fits": [{"id": "F1", "nominal": 25, "fit": "H7/g6"}],
        "stacks": [{"id": "S1", "dims": [{"name": "a", "nominal": 10, "tol": 0.02}, {"name": "b", "nominal": 9.88, "tol": 0.02, "sign": -1}],
                    "limit_lo": 0.05, "limit_hi": 0.2}]})
    easy = [{"name": "a", "nominal": 10, "tol": 0.0}, {"name": "b", "nominal": 9.9, "tol": 0.0, "sign": -1}]
    p = Script([tool("fit", nominal=25, fit="H7/p6"), tool("stackup", dims=easy, limit_lo=0, limit_hi=1), tool("part", kind="bearing", size="608"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=4)
    h = (tmp_path / ".oresme" / "history.jsonl").read_text()
    assert "spec fixes the fit" in h and "spec fixes the dimension chain" in h and '\\"bore_mm\\": 8' in h
    assert res.delivered 
