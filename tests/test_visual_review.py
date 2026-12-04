import json

import numpy as np

from oresme.harness import visual_loop as vl
from oresme.providers.base import Completion
from oresme.tools import visual_review as vr


def box(name, lo, hi):
    lo, hi = np.array(lo, float), np.array(hi, float)
    v = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    t = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return {"name": name, "verts": v, "tris": np.array(t)}


def figure(foot_w):
    return [box("head", (-5, -5, 170), (5, 5, 190)), box("neck", (-3, -3, 160), (3, 3, 170)), box("torso_left", (-6, 0, 100), (6, 14, 160)),
            box("torso_right", (-6, -14, 100), (6, 0, 160)),
            box("left_thigh", (-4, 5, 60), (4, 13, 100)), box("right_thigh", (-4, -13, 60), (4, -5, 100)),
            box("left_shank", (-3, 5, 20), (3, 11, 60)), box("right_shank", (-3, -11, 20), (3, -5, 60)),
            box("left_foot", (-4, 9 - foot_w / 2, 10), (12, 9 + foot_w / 2, 20)), box("right_foot", (-4, -9 - foot_w / 2, 10), (12, -9 + foot_w / 2, 20))]


def test_detect_and_flipper_flagged():
    assert vr.detect_class(figure(8)) == "humanoid"
    bad = vr.review("x", parts=figure(30))
    ids = {f["id"]: f for f in bad["findings"]}
    assert ids["foot_width"]["severity"] == "fail" and ids["foot_width"]["dev"] > 1
    assert bad["gate"] == "block" or bad["n_fail"] >= 1
    assert "not safety" in vr.render_text(bad).lower()


def test_metrics_and_floating():
    parts = [box("a", (0, 0, 0), (10, 10, 10)), box("b", (0, 0, 40), (10, 10, 50))]
    r = vr.review("x", parts=parts)
    assert r["metrics"]["contact_components"] == 2 and r["metrics"]["floating_parts"]
    assert r["class"] is None and r["gate"] != "block"
    assert 0 < r["metrics"]["front"]["fill_ratio"] <= 1


def test_hidden_part_and_symmetry():
    parts = [box("shell", (0, 0, 0), (100, 100, 100)), box("inner", (45, 45, 45), (55, 55, 55))]
    r = vr.review("x", parts=parts)
    assert "inner" in r["metrics"]["hidden_parts"]
    sym = vr.review("x", parts=[box("a", (-5, -5, 0), (5, 5, 30))])
    assert sym["metrics"]["front"]["lr_symmetry_error"] < 0.05


def test_critique_parse_rejects_claims():
    c, rej = vl.parse_critique(json.dumps({"scores": {"silhouette": 2, "bogus": 3, "stance": 9}, "worst_first": ["slab"],
                                           "edits": [{"part": "foot", "change": "narrow sole to 55 mm"}, {"part": "x", "change": "now passes"}, {"nope": 1}]}))
    assert c["scores"] == {"silhouette": 2} and len(c["edits"]) == 1 and len(rej) == 2


def test_loop_metrics_only_and_cap(tmp_path, monkeypatch):
    seq = iter([30, 12, 8])
    reps = lambda: vr.review("x", parts=figure(next(seq)))
    monkeypatch.setattr(vl, "review", lambda *a, **k: reps())
    class P:                                  # text-only provider: no complete_with_images
        name = "t"
        def complete(self, m):
            assert "No image is available" in m[0].content
            return Completion(json.dumps({"scores": {}, "worst_first": [], "edits": [{"part": "left_foot", "change": "narrow sole"}]}), "t")
    rounds = vl.run_loop("x", P(), lambda e: "next.step", tmp_path, max_iters=3)
    assert 2 <= len(rounds) <= 3 and rounds[1].report["canon_score"] < rounds[0].report["canon_score"]
    assert "foot_width" in vl.deltas(rounds)


def test_gate_tiers():
    assert vr.gate_status({"class": "humanoid", "n_fail": 2, "n_warn": 0, "worst_dev": 0.6}) == "block"
    assert vr.gate_status({"class": "humanoid", "n_fail": 1, "n_warn": 0, "worst_dev": 0.6}) == "advisory"
    assert vr.gate_status({"class": "arm", "n_fail": 5, "n_warn": 0, "worst_dev": 3.0}) == "advisory"
    assert vr.gate_status({"class": None, "n_fail": 0, "n_warn": 0, "worst_dev": 0}) == "pass"
