import json

import numpy as np
import pytest
import trimesh

from oresme.agent.runner import run_agent
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Completion
from oresme.tools import print3d as p
from oresme.tools import slicer
from oresme.tools.cad import run_cad_script
from oresme.tools.dfm import _mesh_from_step


def mesh_of(script, tmp_path):
    return _mesh_from_step(run_cad_script(script, tmp_path).step_path)


def box(e, c):
    return trimesh.creation.box(e, transform=trimesh.transformations.translation_matrix(c))


T_BAR = "from build123d import *\nresult = Box(10,10,10) + Pos(0,0,5)*Box(40,10,4)\n"
BRIDGE = "from build123d import *\nresult = Pos(-15,0,5)*Box(10,20,10) + Pos(15,0,5)*Box(10,20,10) + Pos(0,0,11.5)*Box(40,20,3)\n"
THIN = "from build123d import *\nresult = Box(30,30,20) - Pos(0,0,0.6)*Box(28.8,28.8,20)\n"   # 0.6 mm walls and floor


def test_cube_is_clean():
    m = box((20, 20, 20), (0, 0, 10))
    e = p.evaluate_orientation(m, [0, 0, 1])
    assert e["support_area_mm2"] == 0 and e["longest_bridge_mm"] == 0
    assert e["bed_contact_mm2"] == pytest.approx(400, rel=1e-6) and e["height_mm"] == pytest.approx(20)
    h = {x.metric: x.value for x in p.mesh_health(m)}
    assert h["mesh_watertight"] == 1 and h["degenerate_faces"] == 0 and h["body_count"] == 1


def test_open_mesh_is_not_watertight():
    m = box((10, 10, 10), (0, 0, 5))
    m.update_faces(np.arange(len(m.faces))[:-2])   # drop two triangles
    h = {x.metric: x.value for x in p.mesh_health(m)}
    assert h["mesh_watertight"] == 0 and h["open_edges"] > 0


def test_t_bar_overhang_and_orientation(tmp_path):
    m = mesh_of(T_BAR, tmp_path)
    e = p.evaluate_orientation(m, [0, 0, 1])
    assert e["support_area_mm2"] == pytest.approx(2 * 15 * 10, rel=1e-3)      # underside of both arms
    assert e["support_volume_mm3"] > 0
    best = p.orientation_search(m)["best"]
    assert best["support_area_mm2"] == pytest.approx(0, abs=1e-6) and best["bed_contact_mm2"] > 100


def prism(pts, depth):
    """Convex prism: polygon pts in the x-z plane extruded along y."""
    v = [(x, y, z) for x, z in pts for y in (0, depth)]
    return trimesh.convex.convex_hull(np.array(v, float))


def test_overhang_angle_threshold():
    shallow = prism([(0, 0), (40, 0), (0, 20)], 20)     # slope 26.6 deg from horizontal = 63.4 deg from vertical
    steep = prism([(0, 0), (20, 0), (0, 40)], 20)       # slope 63.4 deg from horizontal = 26.6 deg from vertical
    assert p.overhang_analysis(shallow, [0, 0, -1])["area"] == pytest.approx(np.hypot(40, 20) * 20, rel=1e-3)   # slope faces down: needs support
    assert p.overhang_analysis(shallow, [0, 0, 1])["area"] == 0
    assert p.overhang_analysis(steep, [0, 0, -1])["area"] == 0                                              # under 45 deg from vertical: fine
    assert p.overhang_analysis(shallow, [0, 0, -1], angle_deg=70)["area"] == 0                              # looser threshold


def test_bridge_span(tmp_path):
    m = mesh_of(BRIDGE, tmp_path)
    br = p.bridge_analysis(p.oriented(m, [0, 0, 1]))
    assert br["longest"] == pytest.approx(20, abs=0.3)


def test_thin_walls_and_nozzle(tmp_path):
    m = mesh_of(THIN, tmp_path)
    t = p.thin_features(m)
    assert t["min_wall"] == pytest.approx(0.6, abs=0.1)
    ms, det = p.print_measurements(m)
    assert any("single-bead" in w for w in det["warnings"])


def test_wedge_prints_on_a_flat_face():
    wedge = prism([(0, 0), (40, 0), (0, 20)], 20)
    r = p.orientation_search(wedge)
    best = r["best"]
    assert best["support_area_mm2"] == pytest.approx(0, abs=1e-6)
    assert best["bed_contact_mm2"] >= 790          # the 40x20 base or the 44.7x20 slope face is on the bed
    # build direction is exactly the negative normal of a real face
    nrm = [f for f in wedge.face_normals]
    assert any(np.dot(-np.array(best["dir"]), n) > 0.999 for n in nrm)
    assert r["ranked"][0]["score"] <= r["ranked"][-1]["score"]


def test_layer_lines_follow_the_load_axis():
    beam = box((100, 10, 10), (0, 0, 5))
    la = [(np.array([1.0, 0, 0]), 2.0)]
    best = p.orientation_search(beam, load_axes=la)["best"]
    assert abs(best["dir"][0]) < 0.1 and best["layer_load_alignment"] < 0.1      # never stand the beam up


def test_hole_compensation_and_estimate():
    assert p.hole_compensation(5.0) == pytest.approx(0.15) and p.hole_compensation(5.0, vertical=False) == pytest.approx(0.25)
    e = p.estimate_print(box((20, 20, 20), (0, 0, 10)), [0, 0, 1])
    assert e["layers"] == 100 and 0 < e["filament_g"] < 10 and "ESTIMATE" in e["note"]


def test_evidence_labels():
    ms, _ = p.print_measurements(box((20, 20, 20), (0, 0, 10)))
    ev = {m.metric: m.evidence for m in ms}
    assert ev["warp_risk"] == Evidence.ASSUMED and ev["print_time_min_est"] == Evidence.ASSUMED
    assert ev["mesh_watertight"] == Evidence.CALCULATED and ev["longest_bridge_mm"] == Evidence.CALCULATED


def test_parse_gcode():
    g = ("; filament_diameter = 1.75\n; filament_density = 1.24\n; filament used [mm] = 1000.0\n; filament used [cm3] = 2.4\n"
         "; estimated printing time (normal mode) = 1h 2m 3s\n;LAYER_CHANGE\n;TYPE:Perimeter\nG1 X1 Y1 E1.0\n;TYPE:Support material\nG1 X2 E1.0\n;LAYER_CHANGE\n")
    s = slicer.parse_gcode(g)
    assert s["time_min"] == pytest.approx(62.05) and s["layers"] == 2 and s["support_fraction"] == pytest.approx(0.5)
    assert s["filament_g"] == pytest.approx(2.4 * 1.24)


def test_no_slicer_is_reported_not_faked(monkeypatch, tmp_path):
    monkeypatch.setattr(slicer, "usable_slicer", lambda: None)
    r = slicer.slice_mesh(box((10, 10, 10), (0, 0, 5)), tmp_path)
    assert r["ok"] is False and "slicer" in r["error"]
    d = p.full_analysis(None, tmp_path, mesh=box((10, 10, 10), (0, 0, 5)))
    assert d["slice"]["ok"] is False and not any(m.evidence == Evidence.SIMULATED for m in d["measurements"])
    assert "No real slice" in p.render_print_md("x", d, "PLA", 0.2, 0.15)


@pytest.mark.skipif(slicer.usable_slicer() is None, reason="PrusaSlicer not installed")
def test_real_slice_cube(tmp_path):
    m = box((20, 20, 20), (0, 0, 10))
    d = p.full_analysis(None, tmp_path, mesh=m)
    s = d["slice"]
    assert s["ok"] and (tmp_path / "print.gcode").stat().st_size > 1000 and (tmp_path / "print.3mf").exists()
    assert s["stats"]["layers"] == 100 and s["stats"]["support_fraction"] == 0
    assert 0.3 * d["estimate"]["filament_g"] < s["stats"]["filament_g"] < 3 * d["estimate"]["filament_g"]
    ev = {x.metric: x.evidence for x in d["measurements"]}
    assert ev["print_time_min"] == Evidence.SIMULATED and ev["print_time_min_est"] == Evidence.ASSUMED


# ---- harness integration ----
def tool(name, **args):
    return "```tool\n" + json.dumps({"tool": name, "args": args}) + "\n```"


class Script:
    name = "script"
    def __init__(self, replies): self.replies = list(replies)
    def available(self): return True
    def complete(self, messages): return Completion(self.replies.pop(0), "script")


def test_assumed_estimate_never_satisfies_and_no_support_gate(tmp_path):
    spec = ProjectSpec("x", "PLA", [Requirement("R1", "under 3 h (estimate)", "print_time_min_est", "<=", 180, "min")], supports_allowed=False)
    r = run_agent(spec, Script([tool("set_design", script=BRIDGE), tool("build"), tool("finish"), tool("finish")]), tmp_path, max_steps=4)
    assert not r.delivered                                           # assumed time cannot pass; 20 mm bridge only fails if oriented badly
    led = {k: v[0] for k, v in r.state.ledger.items()}
    assert led["mesh_watertight"].value == 1 and led["print_time_min_est"].evidence == Evidence.ASSUMED


def test_print_tools_and_rules(tmp_path):
    spec = ProjectSpec("x", "PLA", [Requirement("R1", "supportless", "support_fraction", "<=", 0.02, ""),
                                    Requirement("R2", "flat in modeled pose", "asmodeled_support_fraction", "<=", 0.02, "")], supports_allowed=False)
    rep = Script([tool("set_design", script=T_BAR), tool("build"), tool("print_check"), tool("orient"), tool("slice", layer_height=0.2, infill=0.15), tool("finish")])
    r = run_agent(spec, rep, tmp_path, max_steps=6)
    led = {k: v[0] for k, v in r.state.ledger.items()}
    assert led["support_fraction"].value < 0.02                      # best orientation is support-free
    assert led["asmodeled_support_fraction"].value > 0.02            # modeled upright it is not
    assert not r.delivered                                           # so the as-modeled requirement fails honestly
    if slicer.usable_slicer():
        assert led["print_time_min"].evidence == Evidence.SIMULATED
    else:
        assert "print_time_min" not in led


TOUCHING = ("from build123d import *\n"      # open box + lid whose skirt rim sits exactly on the box wall rim (merged mesh: non-manifold rim edges)
            "base = Pos(0,0,5)*(Box(30,30,10) - Pos(0,0,1)*Box(26,26,10))\n"
            "lid = Pos(0,0,13)*(Box(30,30,6) - Pos(0,0,-1)*Box(26,26,6))\n"
            "result = Compound(children=[base, lid])\n")
OVERHANG_ASM = ("from build123d import *\n"
                "result = Compound(children=[Box(20,20,10), Pos(40,0,0)*(Box(10,10,10) + Pos(10,0,5)*Box(20,10,4))])\n")   # cube + T-bar part


def test_assembly_is_analysed_per_solid(tmp_path):
    mesh = mesh_of(TOUCHING, tmp_path)
    assert len(mesh.metadata["parts"]) == 2
    merged = p.mesh_health(trimesh.Trimesh(mesh.vertices, mesh.faces))      # the old behaviour: one merged mesh
    assert {m.metric: m.value for m in merged}["mesh_watertight"] == 0.0
    ms, det = p.print_measurements(mesh)
    d = {m.metric: m.value for m in ms}
    assert d["mesh_watertight"] == 1.0 and d["body_count"] == 2 and d["printable_orientation_ok"] == 1.0
    assert len(det["parts"]) == 2 and det["orientation"]["label"].startswith("per-part")


def test_assembly_reports_per_part_orientation_and_layout(tmp_path):
    mesh = mesh_of(OVERHANG_ASM, tmp_path)
    ms, det = p.print_measurements(mesh)
    names = {q["name"] for q in det["parts"]}
    assert len(names) == 2
    assert all("label" in q["orientation"] for q in det["parts"])
    om = p.oriented_for(mesh, det)
    assert abs(om.bounds[0][2]) < 1e-6 and om.is_volume or om.volume > 0
    assert abs(om.volume - sum(abs(q["volume_mm3"]) for q in det["parts"])) / om.volume < 0.02
    md = p.render_print_md("asm", {**det, "hole_guidance": [], "recommended": p.recommend_settings(det, False)}, "PLA", 0.2, 0.15)
    assert "| part |" in md


def test_pair_gaps_flags_fuse_zone():
    import trimesh
    from oresme.tools.print3d import pair_gap_warnings, pair_gaps
    a = trimesh.creation.box((10, 10, 10)); b = trimesh.creation.box((10, 10, 10)); b.apply_translation([10.15, 0, 0])
    c = trimesh.creation.box((10, 10, 10)); c.apply_translation([-10.4, 0, 0])
    g = pair_gaps([("a", a), ("b", b), ("c", c)])
    gaps = {(x["a"], x["b"]): x["gap_mm"] for x in g}
    assert 0.1 < gaps[("a", "b")] < 0.2 and 0.35 < gaps[("a", "c")] < 0.45
    w = pair_gap_warnings(g)
    assert len(w) == 1 and "a | b" in w[0]


def test_assembly_slices_each_part_into_its_own_3mf(tmp_path):
    import pytest
    import trimesh
    from oresme.tools import slicer
    from oresme.tools.print3d import full_analysis
    if not slicer.usable_slicer():
        pytest.skip("PrusaSlicer not installed")
    a = trimesh.creation.box((30, 20, 10)); b = trimesh.creation.box((20, 20, 8)); b.apply_translation([40, 0, 0])
    big = trimesh.creation.box((300, 30, 5)); big.apply_translation([0, 100, 0])
    m = trimesh.util.concatenate([a, b, big]); m.metadata["parts"] = [("a", a), ("b", b), ("big", big)]
    det = full_analysis(None, tmp_path, mesh=m)
    sl = det["slice"]
    assert (tmp_path / "parts" / "a.3mf").stat().st_size > 0 and (tmp_path / "parts" / "b.3mf").stat().st_size > 0
    assert sl["partial"] and not sl["ok"] and any("big" in e and "exceeds" in e for e in sl["errors"])   # oversize part is reported, not dropped
