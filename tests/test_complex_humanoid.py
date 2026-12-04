"""Complex humanoid subassemblies (lab/projects/humanoid/complex): articulated hand+wrist+forearm, head+neck, waist.
Build is valid (one solid per labelled part), every declared pin joint has a pin in both parts with 0.15-0.6 mm clearance and >= 2d engagement
(the slewing-ring yaw joint is an accepted exception), joined parts are not fused, and the rest pose has no interference.  Slow (OCC booleans)."""
import itertools
import runpy
from pathlib import Path

import pytest

from oresme.tools import assembly as A
from oresme.tools import joints as JT
from oresme.tools import mechanism as MC

ROOT = Path(__file__).resolve().parents[1] / "lab" / "projects" / "humanoid" / "complex"
pytestmark = pytest.mark.skipif(not ROOT.exists(), reason="lab/projects/humanoid/complex not present")
MIN_PARTS = {"hand": 50, "head_neck": 40, "waist": 30}
NO_PIN_OK = {"waist": {"waist_yaw"}}          # thin-section ball ring: no pin, supported by races + 24 balls
_CACHE: dict = {}


def build(name):
    if name not in _CACHE:
        ns = runpy.run_path(str(ROOT / name / "design.py"), init_globals={"P": {}, "A": A})
        shape = ns["result"]
        kids = list(shape.children)
        names = [k.label for k in kids]
        mech = MC.validate_mech(ns["MECH"], names)
        _CACHE[name] = (ns, shape, kids, names, mech)
    return _CACHE[name]


def interference(kids, names, mech, q, tol=0.5, skip_same_link=True):
    links = {n: list(k.solids()) for n, k in zip(names, kids)}
    T = MC.poses(mech, q)
    moved = {l: [s.moved(MC._loc(T[MC.link_of(mech, l)])) for s in ss] for l, ss in links.items()}
    bb = {l: moved[l][0].bounding_box() for l in moved}
    bad = []
    for a, b in itertools.combinations(sorted(moved), 2):
        if skip_same_link and MC.link_of(mech, a) == MC.link_of(mech, b):
            continue
        A_, B_ = bb[a], bb[b]
        if (A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z):
            continue
        r = moved[a][0].intersect(moved[b][0])
        v = 0.0 if r is None else float(sum(x.volume for x in r.solids()))
        if v > tol:
            bad.append((a, b, round(v, 2)))
    return bad


@pytest.mark.parametrize("name", ["waist", "hand", "head_neck"])
def test_build_valid_and_single_solid_parts(name):
    ns, shape, kids, names, mech = build(name)
    assert shape.is_valid
    assert len(kids) >= MIN_PARTS[name]
    assert len(kids) == len(list(shape.solids())), "every labelled part must be exactly one solid"
    assert len(set(names)) == len(names)
    assert all(k.volume > 0 for k in kids)


@pytest.mark.parametrize("name", ["waist", "hand", "head_neck"])
def test_joint_pins_clearance_and_no_fusing(name):
    ns, shape, kids, names, mech = build(name)
    sol = [k.solids()[0] for k in kids]
    idx = {n: i for i, n in enumerate(names)}
    matches = JT.pin_matches([JT.cylinder_faces(s) for s in sol])
    missing, fused = [], []
    for j in mech["joints"]:
        if j["type"] != "revolute":
            continue
        a, b = idx.get(j["parent"], -1), idx[j["child"]]
        if a < 0:
            continue
        if j["name"] not in NO_PIN_OK.get(name, set()) and not JT.joint_pin_ok(a, b, matches):
            missing.append(j["name"])
        if JT._dist(sol[a], sol[b]) < JT.FUSE_DIST:
            fused.append(j["name"])
    assert not missing, f"joints without a valid pin: {missing}"
    assert not fused, f"fused joints: {fused}"
    clr = [m["clearance"] for m in matches if JT._valid(m)]
    assert clr and JT.CLR_LO <= min(clr) and max(clr) <= JT.CLR_HI


@pytest.mark.parametrize("name", ["waist", "hand", "head_neck"])
def test_rest_pose_and_declared_poses_interference_free(name):
    ns, shape, kids, names, mech = build(name)
    assert interference(kids, names, mech, {}, skip_same_link=False) == []
    poses = ns.get("POSES", {})
    for pn in list(poses)[:3]:
        assert interference(kids, names, mech, poses[pn]) == [], pn


def test_hand_tendon_closed_form_and_proportions():
    ns, *_ = build("hand")
    T = ns["TENDON"]
    for f in ("index", "middle", "ring", "pinky"):
        tot = T[f]["dL_palmar_full_total_mm"]
        assert -80 < tot < -10                    # palmar tendon path shortens when the finger flexes
        assert T[f]["dL_elastic_full_total_mm"] > 0   # dorsal return elastic stretches
        assert all(j["dL_palmar_full_mm"] < 0 for j in T[f]["joints"])
    assert 0.7 < ns["ZP"] / (3 * ns["FING"]["middle"]["L"][1]) < 1.6


def test_hand_spool_takeup_covers_grasp_with_margin():
    from oresme.tools.tendon_check import check_tendon_hand
    ns, *_ = build("hand")
    T = ns["TENDON"]
    r = check_tendon_hand(ns["SPOOL_R"], {f: T[f]["dL_palmar_grasp_total_mm"] for f in ("index", "middle", "ring", "pinky")})
    assert r["ok"], r
    labels = {k.label for k in build("hand")[2]}
    assert "palm_pad" in labels and "forearm_palmar" in labels
