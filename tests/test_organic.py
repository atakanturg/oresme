"""Organic humanoid helpers (src/oresme/tools/organic.py) and the organic humanoid build (lab/projects/humanoid/organic)."""
import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("build123d")
from build123d import Box, Pos  # noqa: E402

from oresme.tools import organic as OG  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ORG = ROOT / "lab/projects/humanoid/organic"


def test_canon_head_is_one_seventh_five():
    d = OG.canon_dims(750.0)
    assert d["head"] == pytest.approx(100.0)
    assert d["shoulder_width"] == pytest.approx(0.259 * 750)
    rows = OG.canon_report({"head": 100.0}, 750.0)
    assert rows[0]["ratio_to_canon"] == 1.0


def test_loft_valid_and_inside_sections():
    secs = [(0, 0, 0, 20, 15), (30, 2, 0, 24, 18), (60, 0, 0, 16, 12)]
    s = OG.loft(secs, "z")
    assert s.is_valid and s.volume > 0
    bb = s.bounding_box()
    assert bb.min.Z == pytest.approx(0, abs=0.5) and bb.max.Z == pytest.approx(60, abs=0.5)
    assert OG.loft_extent_check(s, secs) == 0.0


def test_caps_have_separated_stations_and_nested_hollow():
    secs = [(0, 0, 0, 20, 15), (40, 0, 0, 22, 17)]
    full = OG.with_caps(secs, 8, 8)
    ss = [q[0] for q in full]
    assert ss == sorted(ss) and min(np.diff(ss)) > 1.0
    outer, inner = OG.hollow(secs, "z", 2.0, r0=8, r1=8)
    assert outer.volume > inner.volume > 0
    shell = outer - inner
    assert shell.is_valid and len(shell.solids()) == 1
    assert shell.volume == pytest.approx(outer.volume - inner.volume, rel=1e-3)


def test_fit_contains_core_and_clears_obstacle():
    core = [Pos(0, 0, 50) * Box(20, 30, 100)]
    avoid = [Pos(60, 0, 50) * Box(20, 40, 100)]          # neighbour on +x
    secs = OG.fit_sections(core, avoid, "z", [5, 25, 50, 75, 95], margin=3.0, gap=1.5, n_exp=2.4)
    k = 2 ** (1 / 2.4)
    for s, cu, cv, a, b in secs:
        assert cu - a <= -10 * k + 0.01 and cv - b <= -15 * k + 0.01       # core corners fit the superellipse
        assert cu + a <= 50 - 1.5 + 0.5                                      # never reaches the obstacle face at x=50 (minus gap)


def test_hand_is_one_valid_solid_with_human_length():
    h = OG.hand((0, 0, 0), length=82.0, palm_w=34.0, palm_t=21.0)
    assert h.is_valid and len(h.solids()) == 1
    bb = h.bounding_box()
    assert 70 < bb.size.Z < 100 and bb.max.Z <= 4.0


def test_head_profile_dimensions():
    hs = OG.head_sections(158.0, 100.0, 92.0, 96.0)
    assert hs[0][0] == 158.0 and hs[-1][0] == pytest.approx(258.0)
    assert max(q[4] for q in hs) == pytest.approx(46.0)
    assert OG.loft(hs, "z", 2.3).is_valid


def test_capsule_and_split():
    c = OG.capsule((0, 0, 0), (0, 0, 30), 5, 4)
    assert c.is_valid and c.volume > 0
    lo, hi = OG.split_plane(Pos(0, 0, 0) * Box(10, 10, 10), "z", 0.0)
    assert lo.volume == pytest.approx(500, rel=1e-3) and hi.volume == pytest.approx(500, rel=1e-3)


# ------------------------------------------------------------------ the built humanoid (skipped until lab/projects/humanoid/organic/build_organic.py has run)
RES = ORG / "sim/results.json"
STEP = ORG / "export/humanoid_unified.step"
needs_build = pytest.mark.skipif(not (RES.exists() and STEP.exists()), reason="organic humanoid not built")


@needs_build
def test_built_shapes_valid_count_and_no_interference():
    from build123d import import_step
    comp = import_step(str(STEP))
    sol = comp.solids()
    assert len(sol) >= 40 and all(s.is_valid and s.volume > 0 for s in sol)
    res = json.loads(RES.read_text())
    assert res["assembly"]["clashes_over_0p5mm3"] == []


@needs_build
def test_built_bbox_and_proportions_sane():
    from build123d import import_step
    bb = import_step(str(STEP)).bounding_box()
    height = bb.size.Z
    assert 740 < height < 780                                   # same figure height as the boxy v1 (748 mm) +- the taller head
    assert 150 < bb.size.Y < 360 and 60 < bb.size.X < 200
    res = json.loads(RES.read_text())
    assert 3.0 < res["mass"]["total_kg"] < 6.5
    # joints / sole identical to v1 -> mates and sim stay valid
    v1 = json.loads((ROOT / "lab/projects/humanoid/unified/sim/results.json").read_text())
    assert res["assembly"]["mates"] == v1["assembly"]["mates"]
