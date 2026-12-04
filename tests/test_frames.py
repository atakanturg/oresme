import csv
import json
import math
from pathlib import Path

import pytest

from oresme.agent.runner import run_agent
from oresme.harness.spec import ProjectSpec, frame_case_from_dict, spec_from_dict, specify_project
from oresme.providers.base import Completion
from oresme.tools import frames as fm
from oresme.tools.cad import run_cad_script

E_S = 210000.0                                   # Steel-S235 in the library
SEC = {"A": 400.0, "Iy": 1e5, "Iz": 1e5, "J": 2e5, "w": 20, "h": 20}          # custom section: symmetric, 20x20 outer
STEEL = "Steel-S235"


def tool(name, **args):
    return "```tool\n" + json.dumps({"tool": name, "args": args}) + "\n```"


class Script:
    name = "script"
    def __init__(self, replies): self.replies = list(replies)
    def available(self): return True
    def complete(self, messages): return Completion(self.replies.pop(0), "script")


def _bar(L, ends=None, n=1, prof=None, direction=(1, 0, 0)):
    nodes = {f"N{i}": [direction[0] * L * i / n, direction[1] * L * i / n, direction[2] * L * i / n] for i in range(n + 1)}
    mem = [{"id": f"M{i}", "a": f"N{i}", "b": f"N{i + 1}", "profile": prof or dict(SEC), "material": STEEL, **({"ends": ends} if ends else {})} for i in range(n)]
    return {"nodes": nodes, "members": mem}


def test_cantilever_tip_deflection_and_stress():
    L, P = 1000.0, 100.0
    r = fm.analyze(_bar(L, n=2), {"supports": [{"node": "N0", "fix": "fixed"}], "loads": [{"node": "N2", "force": [0, 0, -P]}]}, modes=0)
    assert r.max_deflection_mm == pytest.approx(P * L**3 / (3 * E_S * 1e5), rel=1e-6)
    assert max(m["sigma"] for m in r.members) == pytest.approx(P * L * 10 / 1e5, rel=1e-6)          # M c / I
    assert r.equilibrium_error < 1e-9
    assert r.reactions["N0"][2] == pytest.approx(P, rel=1e-9)


def test_simply_supported_udl_and_point_load():
    L = 1200.0
    sup = [{"node": "N0", "fix": ["ux", "uy", "uz", "rx"]}, {"node": "N2", "fix": ["uy", "uz"]}]
    u = fm.analyze(_bar(L, n=2), {"supports": sup, "loads": [{"member": "M0", "w": [0, 0, -0.2]}, {"member": "M1", "w": [0, 0, -0.2]}]}, modes=0)
    assert u.max_deflection_mm == pytest.approx(5 * 0.2 * L**4 / (384 * E_S * 1e5), rel=1e-6)       # mid-span sits on a node
    p = fm.analyze(_bar(L, n=2), {"supports": sup, "loads": [{"node": "N1", "force": [0, 0, -300]}]}, modes=0)
    assert p.max_deflection_mm == pytest.approx(300 * L**3 / (48 * E_S * 1e5), rel=1e-6)
    one = fm.analyze(_bar(L, n=1), {"supports": sup[:1] + [{"node": "N1", "fix": ["uy", "uz"]}], "loads": [{"member": "M0", "w": [0, 0, -0.2]}]}, modes=0)
    assert one.max_deflection_mm == pytest.approx(5 * 0.2 * L**4 / (384 * E_S * 1e5), rel=1e-6)    # mid-span station inside ONE element (particular solution)
    pin = fm.analyze(_bar(L, ends=["pinned", "pinned"]), {"supports": [{"node": "N0", "fix": ["ux", "uy", "uz"]}, {"node": "N1", "fix": ["uy", "uz"]}], "loads": [{"member": "M0", "w": [0, 0, -0.2]}]}, modes=0)
    assert pin.max_deflection_mm == pytest.approx(5 * 0.2 * L**4 / (384 * E_S * 1e5), rel=1e-6)    # released ends recover the internal rotation
    fix = fm.analyze(_bar(L), {"supports": [{"node": "N0", "fix": "fixed"}, {"node": "N1", "fix": "fixed"}], "loads": [{"member": "M0", "w": [0, 0, -0.2]}]}, modes=0)
    assert fix.max_deflection_mm == pytest.approx(0.2 * L**4 / (384 * E_S * 1e5), rel=1e-6)


def test_portal_frame_sway():
    h, Lb, P = 3000.0, 4000.0, 5000.0
    big = dict(SEC, Iy=1e9, Iz=1e9)
    fr = {"nodes": {"A": [0, 0, 0], "B": [0, 0, h], "C": [Lb, 0, h], "D": [Lb, 0, 0]},
          "members": [{"id": "AB", "a": "A", "b": "B", "profile": dict(SEC), "material": STEEL}, {"id": "BC", "a": "B", "b": "C", "profile": big, "material": STEEL},
                      {"id": "CD", "a": "C", "b": "D", "profile": dict(SEC), "material": STEEL}]}
    r = fm.analyze(fr, {"supports": [{"node": "A", "fix": "fixed"}, {"node": "D", "fix": "fixed"}], "loads": [{"node": "B", "force": [P, 0, 0]}]}, modes=0)
    assert r.max_deflection_mm == pytest.approx(P * h**3 / (24 * E_S * 1e5), rel=2e-3)          # rigid beam, fixed bases
    assert r.equilibrium_error < 1e-9


def test_truss_member_forces_by_method_of_joints():
    pin = ["pinned", "pinned"]
    fr = {"nodes": {"A": [0, 0, 0], "B": [2000, 0, 0], "C": [1000, 0, 1000]},
          "members": [{"id": "AC", "a": "A", "b": "C", "profile": "SHS30x3", "ends": pin}, {"id": "BC", "a": "B", "b": "C", "profile": "SHS30x3", "ends": pin},
                      {"id": "AB", "a": "A", "b": "B", "profile": "SHS30x3", "ends": pin}]}
    r = fm.analyze(fr, {"supports": [{"node": "A", "fix": ["ux", "uy", "uz"]}, {"node": "B", "fix": ["uy", "uz"]}, {"node": "C", "fix": ["uy"]}],
                        "loads": [{"node": "C", "force": [0, 0, -1000]}]}, modes=0)
    m = {x["id"]: x for x in r.members}
    assert m["AC"]["N_max_compr"] == pytest.approx(500 / math.sin(math.radians(45)), rel=1e-6)
    assert m["BC"]["N_max_compr"] == pytest.approx(500 / math.sin(math.radians(45)), rel=1e-6)
    assert m["AB"]["N_max_tens"] == pytest.approx(500.0, rel=1e-6)
    assert m["AB"]["N_max_compr"] == pytest.approx(0.0, abs=1e-6)
    assert r.equilibrium_error < 1e-9


def test_euler_buckling_and_johnson_and_split_column():
    sup = [{"node": "N0", "fix": ["ux", "uy", "uz", "rz"]}, {"node": "N1", "fix": ["ux", "uy"]}]
    L, P = 3000.0, 1000.0
    col = _bar(L, ends=["pinned", "pinned"], direction=(0, 0, 1))
    pe = math.pi**2 * E_S * 1e5 / L**2
    m, _ = fm.frame_metrics(col, {"supports": sup, "loads": [{"node": "N1", "force": [0, 0, -P]}]}, modes=0)
    assert m["frame_buckling_factor"] == pytest.approx(pe / P, rel=1e-6)
    split = _bar(L, ends=None, n=2, direction=(0, 0, 1))
    split["members"][0]["ends"] = split["members"][1]["ends"] = ["pinned", "pinned"]
    sup2 = [{"node": "N0", "fix": ["ux", "uy", "uz", "rz"]}, {"node": "N1", "fix": ["ux", "uy"]}, {"node": "N2", "fix": ["ux", "uy"]}]
    m2, _ = fm.frame_metrics(split, {"supports": sup2, "loads": [{"node": "N2", "force": [0, 0, -P]}]}, modes=0)
    assert m2["frame_buckling_factor"] == pytest.approx(pe / P, rel=1e-6)             # an intermediate node does not shorten the column
    short = _bar(100.0, ends=["pinned", "pinned"], direction=(0, 0, 1))
    ms, _ = fm.frame_metrics(short, {"supports": sup, "loads": [{"node": "N1", "force": [0, 0, -P]}]}, modes=0)
    sy = 235.0
    pe_s = math.pi**2 * E_S * 1e5 / 100.0**2
    assert ms["frame_buckling_factor"] == pytest.approx(400 * sy * (1 - sy * 400 / (4 * pe_s)) / P, rel=1e-6)    # Johnson parabola


def test_cantilever_first_mode_with_consistent_mass():
    L = 1000.0
    r = fm.analyze(_bar(L, n=4), {"supports": [{"node": "N0", "fix": "fixed"}], "loads": []}, modes=3)
    ana = 1.875104**2 / (2 * math.pi) * math.sqrt(E_S * 1e5 / (7.85e-9 * 400 * L**4))
    assert r.freqs[0] == pytest.approx(ana, rel=0.01)
    assert r.freqs[1] == pytest.approx(r.freqs[0], rel=1e-6) and r.freqs[2] == pytest.approx(6.267 * ana, rel=0.03)      # y/z pair, then the second bending mode


def test_bracket_joint_is_between_pinned_and_rigid_and_extrusion_is_never_rigid():
    def tip(prof, joints=None, joint_default="rigid"):
        fr = {"nodes": {"B": [0, 0, 0], "T": [0, 0, 600], "R": [600, 0, 600]}, "members": [{"id": "col", "a": "B", "b": "T", "profile": prof}, {"id": "arm", "a": "T", "b": "R", "profile": prof}],
              "joint_default": joint_default, "joints": joints or {}}
        return fm.analyze(fr, {"supports": [{"node": "B", "fix": "fixed"}], "loads": [{"node": "R", "force": [0, 0, -50]}]}, modes=0).max_deflection_mm
    rigid = tip("SHS25x2.5")
    stiff = tip("SHS25x2.5", {"T": {"type": "bracket", "k_rot": 1e7}})
    soft = tip("SHS25x2.5", {"T": {"type": "bracket", "k_rot": 1e5}})
    assert rigid <= stiff < soft                                            # a rotational spring sits between rigid and (unstable) pinned
    assert tip("2020") == pytest.approx(tip("2020", joint_default="bracket"), rel=1e-12)       # 'rigid' T-slot joints are brackets (cannot be welded)
    assert tip("2020") > tip("2020", {"T": {"type": "bracket", "k_rot": 1e9}})
    with pytest.raises(fm.FrameError, match="unstable"):
        tip("SHS25x2.5", joint_default="pinned")                            # an arm pinned to a column is a mechanism


def test_unstable_and_spec_owned_keys_rejected():
    with pytest.raises(fm.FrameError, match="unstable"):
        fm.analyze(_bar(1000.0, ends=["pinned", "pinned"]), {"supports": [{"node": "N0", "fix": ["ux", "uy", "uz"]}], "loads": [{"node": "N1", "force": [0, 0, -10]}]})
    with pytest.raises(fm.FrameError, match="no supports"):
        fm.analyze(_bar(1000.0), {"loads": []})
    with pytest.raises(fm.FrameError, match="owned by the spec"):
        fm.Frame({**_bar(1000.0), "loads": [{"node": "N1", "force": [0, 0, -1]}]})
    with pytest.raises(fm.FrameError, match="unknown profile"):
        fm.get_profile("9999")


def test_profile_library_properties():
    shs = fm.get_profile("SHS40x3")
    assert shs.A == pytest.approx(40 * 40 - 34 * 34) and shs.Iy == pytest.approx((40**4 - 34**4) / 12)
    assert fm.get_profile("CHS48.3x3.2").Iy == pytest.approx(math.pi / 64 * (48.3**4 - 41.9**4))
    assert fm.get_profile("IPE200").Iy == pytest.approx(1.943e7) and fm.get_profile("HEA140").A == 3140
    ang = fm.get_profile("L50x50x5")
    assert ang.A == 475 and 0 < ang.Imin < ang.Iy
    for n in ("2020", "2040", "3030", "4040"):
        p = fm.get_profile(n)
        assert p.family == "aluminium" and "assumed" in p.source and p.bracket_k > 0
        assert p.mass_per_m(2.70) == pytest.approx(p.A * 2.7e-3)
    assert 0.4 < fm.get_profile("2020").mass_per_m(2.70) < 0.6          # ~0.5 kg/m catalogue class
    assert fm.get_profile("2040").Iy > 3 * fm.get_profile("2040").Iz         # strong axis is vertical (h = 40)


def test_cross_validation_against_tet_fea(tmp_path):
    from oresme.tools.fea import Load, Region, run_static
    step = run_cad_script("from build123d import *\nresult = Pos(100,0,0)*Box(200,20,10)\n", tmp_path).step_path
    fe = {m.metric: m.value for m in run_static(step, 68900.0, 0.33, [Region("x", "min")], [Load(Region("x", "max"), (0, 0, -50))], 2.5).measurements}
    fr = {"nodes": {"A": [0, 0, 0], "B": [200, 0, 0]}, "members": [{"id": "M", "a": "A", "b": "B", "profile": "FB20x10", "material": "Al6061-T6"}], "shear": True}
    r = fm.analyze(fr, {"supports": [{"node": "A", "fix": "fixed"}], "loads": [{"node": "B", "force": [0, 0, -50]}]}, modes=0)
    assert r.max_deflection_mm == pytest.approx(fe["deflection_mm"], rel=0.03)
    assert r.members[0]["sigma"] == pytest.approx(fe["max_von_mises_mpa"], rel=0.15)       # FE peak at the clamped corner is mesh dependent


CUBE = {"nodes": {f"{t}{i}": [x, y, z] for t, z in (("B", 0), ("T", 600)) for i, (x, y) in enumerate([(0, 0), (600, 0), (600, 600), (0, 600)])},
        "members": [*({"id": f"V{i}", "a": f"B{i}", "b": f"T{i}", "profile": "2020"} for i in range(4)),
                    *({"id": f"{t}{i}", "a": f"{t}{i}", "b": f"{t}{(i + 1) % 4}", "profile": "2020"} for t in "BT" for i in range(4))]}


def test_cut_list_totals_butt_and_mitre(tmp_path):
    rows = fm.cut_list(CUBE)
    assert sorted((r["length_mm"], r["qty"]) for r in rows) == [(580.0, 8), (600.0, 4)]          # verticals through, rails trimmed by half the leg width at both ends
    assert sum(r["total_length_mm"] for r in rows) == pytest.approx(4 * 600 + 8 * 580)
    assert sum(r["total_mass_g"] for r in rows) == pytest.approx(190 * (4 * 600 + 8 * 580) * 2.70e-3, rel=1e-3)
    path = fm.write_cut_list(CUBE, tmp_path / "cut_list.csv")
    lines = list(csv.reader(open(path)))
    assert lines[0][:6] == ["profile", "material", "length_mm", "angle_a_deg", "angle_b_deg", "qty"] and lines[-1][0] == "TOTAL ALL" and float(lines[-1][7]) == pytest.approx(4 * 600 + 8 * 580)
    loop = {"nodes": {"A": [0, 0, 0], "B": [600, 0, 0], "C": [600, 600, 0], "D": [0, 600, 0]}, "style": "mitre",
            "members": [{"id": f"E{i}", "a": n, "b": "BCDA"[i], "profile": "2020"} for i, n in enumerate("ABCD")]}
    mr = fm.cut_list(loop)
    assert len(mr) == 1 and mr[0]["qty"] == 4 and mr[0]["angle_a_deg"] == pytest.approx(45.0) and mr[0]["angle_b_deg"] == pytest.approx(45.0)
    assert mr[0]["length_mm"] == pytest.approx(620.0)                                              # long point of a 600 mm centre-line mitre on 20 mm profile
    assert mr[0]["mass_g_each"] == pytest.approx(190 * 600 * 2.7e-3, rel=1e-3)
    assert fm.fastener_counts(CUBE) == {"corner bracket 2020": 16, "T-nut 2020": 32, "ISO 4762 M5x10": 32}      # 8 rails x 2 ends, each bracket-jointed to a through column


def _solid_metrics(frame, tmp_path, **kw):
    r = run_cad_script(fm.frame_script(frame), tmp_path, 2.7, part_density=fm.part_densities(frame), **kw)
    return {m.metric: m.value for m in r.measurements}, r


def test_solid_volume_is_area_times_length(tmp_path):
    for prof, L in (("SHS40x3", 500.0), ("2020", 300.0), ("3030", 250.0), ("L50x50x5", 400.0), ("CHS48.3x3.2", 350.0), ("FB40x5", 200.0)):
        fr = {"nodes": {"A": [0, 0, 0], "B": [L, 0, 0]}, "members": [{"id": "M", "a": "A", "b": "B", "profile": prof}]}
        m, _ = _solid_metrics(fr, tmp_path / prof)
        assert m["solid_count"] == 1 and m["is_valid"] == 1
        assert m["volume_mm3"] == pytest.approx(fm.get_profile(prof).A * L, rel=1e-6), prof
    fr = {"nodes": {"A": [0, 0, 0], "B": [0, 300, 400]}, "members": [{"id": "M", "a": "A", "b": "B", "profile": "2020", "roll": 30}]}     # arbitrary direction + roll
    m, _ = _solid_metrics(fr, tmp_path / "skew")
    assert m["volume_mm3"] == pytest.approx(190 * 500.0, rel=1e-6) and m["solid_count"] == 1


def test_frame_solids_bom_and_embedded_frame(tmp_path):
    m, r = _solid_metrics(CUBE, tmp_path)
    assert m["is_valid"] == 1 and m["solid_count"] == 12 + 16 * 5                 # 12 members + 16 brackets x (bracket, 2 T-nuts, 2 screws)
    assert m["bbox_x_mm"] == pytest.approx(620, abs=1) and m["bbox_z_mm"] == pytest.approx(620, abs=1)
    bom = {b["part"]: b["qty"] for b in json.loads(r.step_path.with_name("bom.json").read_text())}
    assert bom["2020 x 600.0 mm"] == 4 and bom["2020 x 580.0 mm"] == 8 and bom["corner bracket 2020"] == 16 and bom["T-nut 2020 (M5)"] == 32 and bom["ISO 4762 M5x10"] == 32
    assert json.loads(r.step_path.with_name("frame.json").read_text()) == json.loads(json.dumps(CUBE))      # embedded frame leaves its description beside the STEP
    cut_mass = 190 * 2.70e-3 * (4 * 600 + 8 * 580)                                  # aluminium members at the library density (per-part override)
    assert cut_mass < m["mass_g"] < cut_mass + 600                                  # + steel hardware, a few hundred grams


def test_frame_in_normal_cad_script(tmp_path):
    script = "from build123d import *\nfrom oresme.tools.frames import frame_solid\nresult = frame_solid(" + json.dumps(CUBE) + ", hardware=False)\n"
    r = run_cad_script(script, tmp_path, 2.7)
    m = {x.metric: x.value for x in r.measurements}
    assert m["solid_count"] == 12 and m["volume_mm3"] == pytest.approx(190 * (4 * 600 + 8 * 580), rel=1e-6)


CASES = [{"id": "F1", "supports": [{"axis": "z", "side": "min", "fix": "pinned"}], "loads": [{"axis": "z", "side": "max", "mass_kg": 20, "mode": "line"}], "self_weight": True}]


def _spec(defl=1.0, extra=()):
    reqs = [{"id": "R1", "text": "deflection", "metric": "frame_max_deflection_mm@F1", "comparator": "<=", "target": defl},
            {"id": "R2", "text": "SF", "metric": "frame_sf@F1", "comparator": ">=", "target": 3},
            {"id": "R3", "text": "mass", "metric": "frame_mass_g", "comparator": "<=", "target": 4500}, *extra]
    return spec_from_dict({"objective": "a 600 mm cube frame carrying a 20 kg plate on top, deflection < 1 mm", "material": "Al6063-T5", "requirements": reqs, "frame_cases": CASES})


def test_agent_frame_flow_and_gate(tmp_path):
    spec = _spec()
    assert spec.frame_cases[0].id == "F1" and spec.frame_cases[0].loads[0]["mass_kg"] == 20
    res = run_agent(spec, Script([tool("set_frame", frame=CUBE), tool("frame_check", case="F1"), tool("finish")]), tmp_path)
    assert res.delivered
    led = {m.metric: m for m in res.state.current_measurements()}
    assert led["frame_max_deflection_mm@F1"].value < 1.0 and led["frame_max_deflection_mm@F1"].evidence.value == "simulated"
    assert led["frame_mass_g"].value == pytest.approx(fm.summary(CUBE)["frame_mass_g"]) and led["member_count"].value == 12
    out = tmp_path / "deliverable"
    assert (out / "frame.json").exists() and (out / "cut_list.csv").exists() and (out / "design.step").exists() and (out / "BOM.csv").exists()
    assert not (out / "frame_error.txt").exists()
    assert "corner bracket 2020" in (out / "BOM.csv").read_text()


def test_agent_cannot_own_loads_and_changed_frame_is_stale(tmp_path):
    spec = _spec()
    bad = {**CUBE, "loads": [{"node": "T0", "force": [0, 0, -1]}]}
    p = Script([tool("set_frame", frame=bad), tool("frame_check", case="F1"), tool("set_frame", frame=CUBE), tool("frame_check", case="F2"), tool("frame_check", case="F1"),
                tool("set_frame", frame={**CUBE, "joint_default": "bracket", "style": "mitre"}), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=7)
    h = [json.loads(l) for l in (tmp_path / ".oresme" / "history.jsonl").read_text().splitlines()]
    results = [x["result"] for x in h if x.get("kind") == "tool" or "result" in x]
    assert any("owned by the spec" in r for r in results) and any("no frame yet" in r for r in results) and any("unknown frame case" in r for r in results)
    assert not res.delivered                                                         # the last set_frame made the earlier frame_check stale
    assert "frame_max_deflection_mm@F1" in res.state.stale_keys()


def test_tight_limit_is_not_verified(tmp_path):
    res = run_agent(_spec(defl=0.05), Script([tool("set_frame", frame=CUBE), tool("frame_check", case="F1"), tool("finish")]), tmp_path, max_steps=3)
    assert not res.delivered


def test_specify_project_maps_frame_prompt():
    reply = json.dumps({"material": "Al6063-T5", "frame_cases": CASES, "load_cases": [],
                        "requirements": [{"id": "R1", "text": "deflection below 1 mm", "metric": "frame_max_deflection_mm@F1", "comparator": "<", "target": 1},
                                         {"id": "R2", "text": "bad", "metric": "frame_sf@F9", "comparator": ">=", "target": 2}]})
    class P:
        name = "p"
        def complete(self, messages): return Completion(reply, "p")
    spec = specify_project("a 600 mm cube frame carrying a 20 kg plate on top, deflection < 1 mm", P(), repair=True)
    assert [c.id for c in spec.frame_cases] == ["F1"] and [r.metric for r in spec.requirements] == ["frame_max_deflection_mm@F1"]
    assert spec.requirements[0].unit == "mm" and any("frame_sf@F9" in m["text"] or "bad" in m["text"] for m in spec.manual_checks)
    assert frame_case_from_dict(CASES[0]).k_buckling == 1.0


def test_lab_task_reference_passes_its_own_spec_and_tightened_variant():
    from oresme.harness.rules import gate_requirements
    from oresme.harness.validation import validate
    from oresme.lab.pipeline import load_task, measure_all
    ref = Path("lab/references/frametable/ref_frame.step")
    if not ref.exists() or not Path("lab/tasks/frame-table-v1/task.json").exists():
        pytest.skip("run python lab/author_frame_table.py first")
    for tid in ("frame-table-v1", "frame-table-v1-t1"):
        t = load_task(tid)
        ms = measure_all(ref, t.spec, Path("/tmp") / f"ft_test_{tid}")
        rep = validate(t.spec.requirements + gate_requirements(t.spec), ms)
        assert rep.all_pass, [(f.requirement.id, f.status) for f in rep.failures()]
