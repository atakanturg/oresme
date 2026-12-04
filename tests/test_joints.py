"""tools/joints.py: pin engagement, fused joints, connectivity, proportions, sweep. Geometric screens; fixtures are 3-phalanx fingers built with build123d."""
import pytest
from build123d import Box, Compound, Cylinder, Pos, Rot

from oresme.harness.rules import advisories, gate_requirements, joint_rules
from oresme.harness.spec import METRICS, ProjectSpec
from oresme.harness.validation import Measurement
from oresme.tools import joints as J
from oresme.tools.mechanism import validate_mech

NAMES = ("palm", "finger_proximal_phalanx", "finger_middle_phalanx", "finger_distal_phalanx")


def _seg(x0, ears, tongue_w, label, slot=3.3, width=14.0):
    """Phalanx body from x0, optional fork ears at +X end (slot half-width `slot`) and a tongue (half-width tongue_w) reaching back 15.7 mm."""
    b = Pos(x0 + (38 if ears else 30) / 2, 0, 0) * Box(38 if ears else 30, width, 10)
    if ears:
        b = b - Pos(x0 + 31, 0, 0) * Box(14, 2 * slot, 12)
    if tongue_w:
        b = b + Pos(x0 - 7.85, 0, 0) * Box(15.7, 2 * tongue_w, 10)
    b.label = label
    return b


def finger(pin_r=1.4, bore_r=1.7, tongue_w=3.0, pins=True, bores=True, mech=False):
    """palm + 3 phalanges + pins. Joint k pin axis is Y at x = x_k - 9, z = 0."""
    xs = [-40, 0, 40, 80]
    parts = []
    palm = Pos(xs[0] - 30, 0, 0) * Box(60, 60, 14)          # slab; its far end meets x = xs[0]+... below
    palm = Pos(-40 + 19 - 49 + 49, 0, 0) * Box(38, 60, 10)   # x in [-40, -2]
    palm = palm - Pos(-40 + 31, 0, 0) * Box(14, 6.6, 12)    # slot for the proximal tongue
    palm.label = "palm"
    parts.append(palm)
    for k, lab in enumerate(NAMES[1:], start=1):
        parts.append(_seg(xs[k], k < 3, tongue_w, lab))
    cuts = [(xs[k] - 9) for k in (1, 2, 3)]
    out, pin_solids = [], []
    for p in parts:
        q = p
        if bores:
            for cx in cuts:
                q = q - Pos(cx, 0, 0) * Rot(90, 0, 0) * Cylinder(bore_r, 30)
        q.label = p.label
        out.append(q)
    if pins:
        for k, cx in enumerate(cuts, start=1):
            pn = Pos(cx, 0, 0) * Rot(90, 0, 0) * Cylinder(pin_r, 14.4)
            pn.label = f"pin_{k}"
            out.append(pn)
    shape = Compound(children=out)
    names = [c.label for c in out]
    m = None
    if mech:
        m = validate_mech({"joints": [{"name": f"j{k}", "type": "revolute", "parent": NAMES[k - 1], "child": NAMES[k], "axis": [0, 1, 0],
                                       "origin": [cx, 0, 0], "range": [0, mech if isinstance(mech, (int, float)) and mech is not True else 20]}
                                      for k, cx in enumerate(cuts, start=1)]}, names)
    return shape, names, m


def metrics(**kw):
    sweep = kw.pop("sweep", False)
    shape, names, m = finger(**kw)
    return J.joint_metrics(shape, names, m, sweep=sweep)


def test_correct_finger_passes():
    r = metrics()
    assert r["joint_count"] == 3 and r["joint_pin_engaged"] == 3 and r["joint_pin_missing"] == 0
    assert r["fused_joint_count"] == 0 and r["assembly_connected_components"] == 1
    assert 0.25 <= r["joint_clearance_min_mm"] <= r["joint_clearance_max_mm"] <= 0.35
    assert r["slender_part_ratio_min"] >= 1.8


def test_fused_joints_flagged():
    r = metrics(tongue_w=3.3)           # tongue fills the slot: zero gap, parts weld in the print
    assert r["fused_joint_count"] >= 3


def test_missing_pins_flagged():
    r = metrics(pins=False)
    assert r["joint_count"] == 3 and r["joint_pin_engaged"] == 0 and r["joint_pin_missing"] == 3


def test_tight_clearance_flagged():
    r = metrics(bore_r=1.5)             # 0.1 mm radial clearance
    assert r["joint_pin_engaged"] == 0 and r["joint_clearance_min_mm"] == pytest.approx(0.1, abs=0.01)


def test_floating_cubes_over_palm_disconnected():
    palm = Box(38, 60, 10); palm.label = "palm"
    cubes = []
    for i in range(3):
        c = Pos(-10 + 12 * i, 0, 25) * Box(8, 8, 8); c.label = f"finger_phalanx_{i}"; cubes.append(c)
    r = J.joint_metrics(Compound(children=[palm, *cubes]), ["palm", *[c.label for c in cubes]], None, sweep=False)
    assert r["assembly_connected_components"] == 4
    assert r.get("slender_part_ratio_min", 9) < 1.8          # cubes are not finger-proportioned


def test_declared_mech_and_sweep():
    shape, names, m = finger(mech=20)
    r = J.joint_metrics(shape, names, m, sweep=True)
    assert r["joint_pin_engaged"] == 3 and "finger_sweep_interference_mm3" in r
    shape, names, m = finger(mech=170)
    big = J.joint_metrics(shape, names, m, sweep=True)["finger_sweep_interference_mm3"]
    assert big > r["finger_sweep_interference_mm3"]           # swinging the phalanges 170 deg collides with the neighbours


def test_unrelated_assembly_untouched():
    a, b = Box(10, 10, 10), Pos(30, 0, 0) * Box(10, 10, 10)
    a.label, b.label = "base", "plate"
    assert J.joint_metrics(Compound(children=[a, b]), ["base", "plate"], None) == {}


def test_metrics_registered_and_rules():
    for k in ("joint_pin_engaged", "joint_count", "joint_clearance_min_mm", "joint_clearance_max_mm", "assembly_connected_components",
              "fused_joint_count", "slender_part_ratio_min", "finger_sweep_interference_mm3"):
        assert k in METRICS
    spec = ProjectSpec(objective="x", material="PLA", requirements=[])
    assert all(r.tier == "advice" for r in joint_rules(spec) if r.id != "x")
    adv = advisories(spec, [Measurement("fused_joint_count", 2.0, "", "calculated")])
    assert any("J-JNT-2" in a for a in adv)
    spec.joints_gate = True
    gates = {r.id for r in joint_rules(spec) if r.tier == "gate"}
    assert {"J-JNT-1", "J-JNT-2", "J-JNT-3", "J-JNT-4", "J-JNT-9"} <= gates
    assert len(gate_requirements(spec)) >= 5


def test_class_enables_gate():
    from oresme.harness.intent import load_defaults
    d = load_defaults()
    for c in ("humanoid_hand", "humanoid_arm", "print_in_place_gadget"):
        assert d["objects"][c]["joints_check"] and d["objects"][c]["single_assembly"]


def test_worker_path_emits_metrics(tmp_path):
    from oresme.tools.cad import run_cad_script
    script = """
from build123d import *
palm = Box(38, 60, 10); palm.label = "palm"
p = Pos(40, 0, 0) * Box(30, 14, 10); p.label = "finger_proximal_phalanx"
result = Compound(children=[palm, p])
"""
    r = run_cad_script(script, tmp_path / "w")
    m = {x.metric: x.value for x in r.measurements}
    assert m["assembly_connected_components"] == 2 and m["slender_part_ratio_min"] >= 1.8


def test_joint_origin_far_flags_part_modelled_at_the_wrong_motor():
    from oresme.tools.joints import joint_origin_far
    box = lambda x, y, z, s: (x - s / 2, y - s / 2, z - s / 2, x + s / 2, y + s / 2, z + s / 2)
    mech = {"joints": [{"name": "r4", "child": "prop4", "origin": [159.0, -159.0, 0.0]}],
            "rigid": {"bell4": "prop4", "screw4": "prop4"}}
    good = {"prop4": box(159, -159, 29, 250), "bell4": box(159, -159, 17, 30), "screw4": box(186, -159, 10, 8)}
    assert joint_origin_far(mech, good) == []
    bad = dict(good, bell4=box(159, 159, 17, 30))              # bell sits at motor 1's position
    assert [m.split(":")[0] for m in joint_origin_far(mech, bad)] == ["bell4"]


def test_quadcopter_registry_glb_has_every_part_at_its_joint():
    import json
    from pathlib import Path
    from oresme.tools.joints import glb_part_bboxes, joint_origin_far
    reg = Path(__file__).resolve().parents[1] / "registry" / "quadcopter-450"
    if not (reg / "renders" / "model.glb").exists():
        return
    mech = json.loads((reg / "sim" / "mech.json").read_text())
    bb = glb_part_bboxes(reg / "renders" / "model.glb")
    assert joint_origin_far(mech, bb) == []
    assert {f"motor_{i}_{k}" for i in range(1, 5) for k in ("bell", "magnets", "shaft")} <= set(bb)


def test_joint_origin_far_measures_to_the_axis_and_is_an_advisory_rule():
    from types import SimpleNamespace
    from oresme.harness.rules import joint_rules
    from oresme.tools.joints import joint_origin_far
    mech = {"joints": [{"name": "roll", "child": "g", "origin": [0.0, 0.0, 0.0], "axis": [1.0, 0.0, 0.0]}], "rigid": {"p": "g"}}
    bb = {"p": (150.0, -5.0, -5.0, 190.0, 5.0, 5.0), "g": (150.0, -5.0, -5.0, 190.0, 5.0, 5.0)}
    assert joint_origin_far(mech, bb) == []                    # far along the axis, but on it: fine
    bb["p"] = (-5.0, 150.0, -5.0, 5.0, 190.0, 5.0)             # 170 mm off the axis
    assert len(joint_origin_far(mech, bb)) == 1
    r = [x for x in joint_rules(SimpleNamespace(joints_gate=True)) if x.metric == "joint_origin_far_count"]
    assert r and r[0].tier == "advice"
