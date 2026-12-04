"""Assembly intelligence: mates + solver, detected mates with fits, fastener selection, disassembly planning, explode vectors."""
import json
import math
import runpy
from pathlib import Path

import pytest
from build123d import Align, Box, Cylinder, Pos, Sphere

from oresme.tools import assembly as A
from oresme.tools import fits
from oresme.tools import standard_parts as sp

MIN = (Align.CENTER, Align.CENTER, Align.MIN)


def _bb(asm, label):
    b = next(it for it in asm.items if it["label"] == label)["shape"].bounding_box()
    return (b.min.X, b.min.Y, b.min.Z), (b.max.X, b.max.Y, b.max.Z)


def _pin_base():
    asm = A.Assembly("pb")
    asm.add("base", Box(40, 40, 10, align=MIN) - Cylinder(4, 10, align=MIN))      # z 0..10, bore d8
    asm.add("pin", Cylinder(4, 30, align=MIN))                                      # z 0..30, shaft d8
    asm.ground("base")
    return asm


def test_concentric_coincident_places_pin_exactly():
    asm = _pin_base()
    asm.concentric(asm.cyl("pin", r=4), asm.cyl("base", r=4, hole=True))
    asm.coincident(asm.plane("pin", "-z"), asm.plane("base", "+z"), offset=2.5)      # pin bottom 2.5 mm above the base top
    asm.unplace(seed=4)
    rep = asm.solve()
    assert rep.converged and rep.residual_max < 1e-9 and not rep.conflicting
    asm.apply(rep)
    lo, hi = _bb(asm, "pin")
    assert lo == pytest.approx((-4, -4, 12.5), abs=1e-6) and hi == pytest.approx((4, 4, 42.5), abs=1e-6)
    # the only freedom left is the spin of the pin about its own axis
    assert rep.dof_total == 1 and rep.dof_nonspin == 0 and rep.per_part["pin"]["kind"].startswith("pure spin")
    assert rep.metrics()["mate_dof_unconstrained"] == 1.0


def test_underconstrained_reports_cylindrical_joint():
    asm = _pin_base()
    asm.concentric(asm.cyl("pin", r=4), asm.cyl("base", r=4, hole=True))
    rep = asm.solve()
    assert rep.dof_total == 2 and rep.per_part["pin"]["dof"] == 2 and "spin + slide" in rep.per_part["pin"]["kind"]
    assert "under-constrained" in rep.status
    asm.add("loose", Box(5, 5, 5))
    assert "loose" in asm.solve().unmated and asm.solve().per_part["loose"]["dof"] == 6


def test_conflicting_and_redundant_mates_are_told_apart():
    asm = _pin_base()
    c = asm.concentric(asm.cyl("pin", r=4), asm.cyl("base", r=4, hole=True))
    asm.coincident(asm.plane("pin", "-z"), asm.plane("base", "+z"), offset=0.0)
    asm.concentric(asm.cyl("pin", r=4), asm.cyl("base", r=4, hole=True))             # same mate again: redundant but consistent
    rep = asm.solve()
    assert rep.redundant >= 4 and not rep.conflicting and "redundant" in rep.status
    asm.coincident(asm.plane("pin", "-z"), asm.plane("base", "+z"), offset=5.0)      # contradicts offset 0
    rep = asm.solve()
    assert rep.conflicting and "CONFLICTING" in rep.status
    assert any(n.startswith("coincident") for n, _ in rep.conflicting)
    assert max(v for _, v in rep.conflicting) == pytest.approx(2.5, abs=0.05)         # least-squares splits the 5 mm contradiction


def test_flush_parallel_distance_and_gear_mates():
    asm = A.Assembly("g")
    asm.add("plate", Box(50, 50, 10, align=MIN))                                      # top z = 10
    asm.add("lid", Box(20, 20, 4, align=MIN))                                         # top z = 4
    asm.add("g1", Cylinder(15, 5, align=MIN) - Cylinder(3, 5, align=MIN))            # z 0..5, bore r3
    asm.add("g2", Cylinder(30, 5, align=MIN) - Cylinder(3, 5, align=MIN))            # twice the pitch radius
    asm.ground("plate")
    asm.flush(asm.plane("lid", "+z"), asm.plane("plate", "+z"), offset=-1.0)         # lid top 1 mm below plate top
    asm.parallel(asm.plane("lid", "+z"), asm.plane("plate", "+z"), same_dir=True)
    asm.concentric(asm.cyl("g1", r=3, hole=True), asm.cyl("g2", r=3, hole=True))
    asm.unplace(seed=2)
    asm.apply(asm.solve())
    assert _bb(asm, "lid")[1][2] == pytest.approx(9.0, abs=1e-6)
    # module 2, z 15 and 30: pitch radii 15 and 30, centre distance 45; internal: |30-15|*2/2 = 15
    a2 = A.Assembly("m")
    a2.add("g1", Cylinder(15, 5, align=MIN) - Cylinder(3, 5, align=MIN))
    a2.add("g2", Cylinder(30, 5, align=MIN) - Cylinder(3, 5, align=MIN))
    a2.ground("g1")
    a2.gear(a2.cyl("g2", r=3, hole=True), a2.cyl("g1", r=3, hole=True), 2.0, 30, 15, direction=(0, 1, 0))
    a2.coincident(a2.plane("g2", "-z"), a2.plane("g1", "-z"), offset=-5.0) if False else a2.flush(a2.plane("g2", "-z"), a2.plane("g1", "-z"))
    a2.unplace(seed=5)
    rep = a2.solve()
    a2.apply(rep)
    lo, hi = _bb(a2, "g2")
    assert ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]) == pytest.approx((0.0, 45.0, 0.0), abs=1e-6)
    assert rep.dof_total == 1
    a3 = A.Assembly("i")
    a3.add("ring", Cylinder(40, 5, align=MIN) - Cylinder(30, 5, align=MIN))
    a3.add("pl", Cylinder(15, 5, align=MIN) - Cylinder(3, 5, align=MIN))
    a3.ground("ring")
    a3.gear(a3.cyl("pl", r=3, hole=True), a3.cyl("ring", r=30, hole=True), 2.0, 15, 30, internal=True, direction=(1, 0, 0))
    a3.unplace(seed=1)
    a3.apply(a3.solve())
    lo, hi = _bb(a3, "pl")
    assert ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2) == pytest.approx((15.0, 0.0), abs=1e-6)


def test_detect_mates_roles_and_fit_classes():
    asm = A.Assembly("d")
    asm.add("housing", Box(60, 60, 20, align=MIN) - Cylinder(11, 20, align=MIN) - Pos(20, 0, 0) * Cylinder(2.25, 20, align=MIN))
    asm.add("bearing", sp.bearing("608"), standard="ISO 15 608")                        # bore 8 OD 22 x 7
    asm.add("bolt", Pos(20, 0, 20) * sp.screw("M4", 16), standard="ISO 4762 M4x16")   # head on the top face, shank down the d4.5 hole
    asm.add("blk", Pos(0, 0, 40) * (Box(40, 40, 10, align=MIN) - Cylinder(10.01, 10, align=MIN)))   # d20.02 hole
    asm.add("pin_hs", Pos(0, 0, 40) * Cylinder(10.0, 10, align=MIN))                              # d20 pin: 0.02 mm diametral clearance
    c = {(x.a.part, x.b.part): x for x in asm.detect_mates(planes=False)}
    bearing = c[("housing", "bearing")]
    assert bearing.role == "bearing OD in housing" and bearing.fit["code"] == "H7/h6" and bearing.fit["suggested"]
    bolt = c[("housing", "bolt")]
    assert bolt.role == "bolt in hole" and bolt.fit["iso273_series"] == "medium" and bolt.fit["hole_d_mm"] == pytest.approx(4.5)
    # d20 pin in a d20.02 hole: 0.02 mm diametral clearance -> tightest listed ISO 286 class that contains it
    f = fits.fit(20.0, "H7/h6")
    hs = c[("blk", "pin_hs")]
    assert hs.fit["code"] == "H7/h6" and f.min_clearance_mm <= 0.02 <= f.max_clearance_mm and hs.fit["evidence"] == "calculated"
    assert "| housing | bearing |" in asm.fit_report()


def test_select_fastener_lengths_and_engagement():
    r = A.select_fastener(10.0, hole_d=4.5, tapped_depth=8.0, tapped_material="steel")
    assert (r["size"], r["length_mm"], r["engagement_mm"]) == ("M4", 14, 4.0) and r["standard"]["screw"] == "ISO 4762 M4x14"
    assert r["tap_drill_mm"] == 3.3 and r["clearance_medium_mm"] == 4.5 and not r["warnings"]
    al = A.select_fastener(10.0, size="M4", tapped_depth=12.0, tapped_material="aluminium")      # 1.5 d = 6 mm engagement -> 16
    assert al["length_mm"] == 16 and al["engagement_mm"] == 6.0
    shallow = A.select_fastener(10.0, size="M4", tapped_depth=5.0, tapped_material="aluminium")
    assert shallow["warnings"] and shallow["length_mm"] == 14                          # shortened to stay clear of the blind-hole bottom
    th = A.select_fastener(13.0, size="M6", washer=True)                              # washers under head and nut, nut M6 5.2, +1 pitch
    assert th["length_mm"] == 25 and th["standard"]["nut"] == "ISO 4032 M6" and th["standard"]["washer"] == "ISO 7089 M6"
    assert sp.lookup("washer", "M6")["thickness_mm"] == 1.6 and sp.lookup("washer", "M6")["outer_d_mm"] == 12.0
    with pytest.raises(ValueError):
        A.select_fastener(10.0, hole_d=5.0)                                            # M5 will not pass a 5.0 mm hole (ISO 273 fine 5.3)


def test_auto_fasteners_places_correct_hardware():
    asm = A.Assembly("joint")
    asm.add("top", Pos(0, 0, 10) * (Box(40, 40, 6, align=MIN) - Pos(10, 0, 0) * Cylinder(2.25, 6, align=MIN) - Pos(-10, 0, 0) * Cylinder(2.25, 6, align=MIN)), material="Al6061-T6")
    asm.add("bot", Box(40, 40, 10, align=MIN) - Pos(10, 0, 0) * Cylinder(1.65, 10, align=MIN) - Pos(-10, 0, 0) * Cylinder(1.65, 10, align=MIN), material="Steel-4140")
    sites = asm.auto_fasteners(place=True)
    assert len(sites) == 2 and all(s.spec["size"] == "M4" and s.spec["length_mm"] == 10 and s.spec["engagement_mm"] == 4.0 for s in sites)
    assert sorted(float(s.point[0]) for s in sites) == pytest.approx([-10.0, 10.0]) and all(float(s.point[2]) == pytest.approx(16.0) for s in sites)
    lo, hi = _bb(asm, "fastener_screw_1")
    assert lo[2] == pytest.approx(6.0, abs=1e-6) and hi[2] == pytest.approx(20.0, abs=1e-6)       # head top = 16 + 4, shank end = 16 - 10
    bom = {r["part"]: r["qty"] for r in asm.bom()}
    assert bom["ISO 4762 M4x10"] == 2
    again = asm.auto_fasteners(place=True)                                             # existing screws are recognised, not duplicated
    assert all(s.existing for s in again) and len([i for i in asm.items if i["standard"]]) == 2


def _stack():
    asm = A.Assembly("stack")
    asm.add("base", Box(60, 60, 10, align=MIN) - Cylinder(3, 10, align=MIN))
    asm.add("mid", Pos(0, 0, 10) * (Box(40, 40, 10, align=MIN) - Cylinder(3, 10, align=MIN)))
    asm.add("cap", Pos(0, 0, 20) * (Box(30, 30, 5, align=MIN) - Cylinder(3, 5, align=MIN)))
    asm.add("bolt", Pos(0, 0, 25) * sp.screw("M5", 20), standard="ISO 4762 M5x20")      # head on top, shank down
    return asm


def test_plan_orders_bolt_first_and_derives_metrics():
    asm = _stack()
    plan = asm.plan_assembly(pitch=0.5)
    assert not plan.trapped
    assert plan.removal_order[0] == ["bolt"] and plan.assembly_order() == ["base", "mid", "cap", "bolt"]
    d = {s.parts[0]: s.direction for s in plan.steps}
    assert d["bolt"] == pytest.approx((0, 0, -1)) and d["cap"] == pytest.approx((0, 0, -1)) and d["mid"] == pytest.approx((0, 0, -1))
    m = plan.metrics
    assert m["trapped_parts"] == 0 and m["assembly_parts"] == 4 and m["assembly_orientation_changes"] == 0
    assert m["assembly_fastener_types"] == 1 and m["assembly_fastener_count"] == 1 and m["assembly_tool_count"] == 1 and m["assembly_steps"] == 5
    assert plan.tools == ["hex key 4 mm"]
    assert A.assembly_metrics(asm)["assembly_steps"] == 5.0
    assert "ISO 4762 M5x20" in plan.markdown("stack")


def test_trapped_part_is_flagged_and_names_its_blocker():
    asm = A.Assembly("trap")
    asm.add("box", Box(30, 30, 30, align=MIN) - Pos(0, 0, 15) * Box(20, 20, 20))     # closed cavity
    asm.add("ball", Pos(0, 0, 15) * Sphere(6))
    asm.add("plate", Pos(60, 0, 0) * Box(20, 20, 5, align=MIN))
    plan = asm.plan_assembly(pitch=0.5)
    assert set(plan.trapped) == {"box", "ball"} and plan.metrics["trapped_parts"] == 2
    assert all("ball" in v for v in plan.trapped["box"].values()) and all("box" in v for v in plan.trapped["ball"].values())
    assert "Trapped parts" in plan.markdown()


def test_explode_vectors_follow_removal_paths_and_separate_parts(tmp_path):
    asm = _stack()
    plan = asm.plan_assembly(pitch=0.5)
    v = asm.explode_vectors
    assert all(abs(v[k][0]) < 1e-9 and abs(v[k][1]) < 1e-9 for k in v)                 # purely along the removal axis
    assert 0 <= v["base"][2] < v["mid"][2] < v["cap"][2] < v["bolt"][2]                # outermost parts move furthest
    ex = asm.exploded()
    kids = {k.label: k for k in ex.children}
    zs = [(kids[n].bounding_box().min.Z, kids[n].bounding_box().max.Z) for n in ("base", "mid", "cap")]
    assert zs[0][1] < zs[1][0] and zs[1][1] < zs[2][0]                                 # no touching in the exploded view
    path = asm.write_assembly_md(tmp_path / "ASSEMBLY.md")
    assert "## Assembly sequence" in Path(path).read_text()


def test_metrics_are_registered_for_the_harness():
    from oresme.harness.spec import METRICS
    for k in ("trapped_parts", "assembly_steps", "mate_dof_unconstrained", "mates_conflicting", "assembly_orientation_changes", "assembly_fastener_types"):
        assert k in METRICS


def test_planetary_gearbox_rebuilt_from_mates_matches_hand_placement():
    root = Path(__file__).resolve().parents[1] / "lab" / "showpieces" / "planetary_gearbox"
    mod = runpy.run_path(str(root / "from_mates.py"))
    hand = mod["build_hand"]()
    for it in hand.items:
        hand._features(it["label"])
    m, n_detected, rep0 = mod["mated_assembly"](hand)
    assert n_detected > 60 and rep0.dof_total > 0                                      # detection alone leaves axial freedoms
    m.unplace(seed=11)
    rep = m.solve()
    assert rep.converged and rep.residual_max < 1e-9 and not rep.conflicting
    assert rep.dof_nonspin == 0                                                        # only rotations about own axes remain
    m.apply(rep)
    rows, worst_axis = mod["compare"](hand, m, rep)
    assert max(r[1] for r in rows) < 1e-6 and worst_axis < 1e-6                         # every COM and every cylinder axis, mm
    for name, com, iou, spin in rows:
        if not spin:
            assert iou > 0.999999, name                                                # fully constrained parts coincide exactly
