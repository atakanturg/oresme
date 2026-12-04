import json
import zipfile

import pytest

from oresme.agent.analysis import fea_measurements, thermal_measurements
from oresme.agent.runner import run_agent
from oresme.agent.state import DesignState
from oresme.agent.tools import Toolbox
from oresme.calc.materials import LIBRARY, MATERIALS, friction, get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.requirements import Requirement
from oresme.harness.rules import advisories, rules_for
from oresme.harness.spec import LoadCase, ProjectSpec, ThermalCase, spec_from_dict
from oresme.tools.cad import run_cad_script
from oresme.tools.fea import load_parts

from test_agent import Script, tool

TWO = '''from build123d import *
a = Box(50, 10, 10); a.label = "a"
b = Pos(50, 0, 0) * Box(50, 10, 10); b.label = "b"
result = Compound(children=[a, b])
'''
BEAM = 'from build123d import *\nresult = Pos(50,0,0)*Box(100,10,10)\n'
LC = LoadCase("LC1", [{"axis": "x", "side": "min"}], [{"axis": "x", "side": "max", "force": [0, 0, -5]}], "tip")


def test_library_sanity():
    assert len(MATERIALS) >= 28
    for m in LIBRARY:
        assert m.density_g_cm3 > 0 and m.E_mpa > 0 and 0 < m.nu < 0.5 and m.yield_mpa > 0 and m.uts_mpa >= m.yield_mpa * 0.99, m.name
        assert m.k_w_mk > 0 and m.cte_um_mk > 0 and m.tmax_c > 0 and m.cost_usd_kg > 0 and m.source and m.mu, m.name
        assert 0 < m.z_strength <= 1 and 0 < m.z_stiffness <= 1
    al = get_material("Al6061-T6")
    assert al.E_mpa == 68900 and al.density_g_cm3 == 2.70 and al.k_w_mk == 167
    assert get_material("PLA").z_strength < 1 < 2 and not al.anisotropic and get_material("PA6-CF").z_strength < get_material("PLA").z_strength
    assert friction("Al6061-T6", "Steel-1018")[0] == pytest.approx(0.61)
    assert get_material("TPU95A").name == "TPU"


def test_multipart_mass_com_inertia(tmp_path):
    ms = {m.metric: m.value for m in run_cad_script(TWO, tmp_path, 1.0, part_density={"a": 2.7, "b": 7.85}).measurements}
    ma, mb = 50 * 100 * 2.7e-3, 50 * 100 * 7.85e-3          # g
    assert ms["part_mass_g@a"] == pytest.approx(ma, rel=1e-6) and ms["mass_g"] == pytest.approx(ma + mb, rel=1e-6)
    com = (ma * 0 + mb * 50) / (ma + mb)
    assert ms["com_x_mm"] == pytest.approx(com, rel=1e-6) and ms["com_y_mm"] == pytest.approx(0, abs=1e-6)
    # I_yy about the COM: two boxes (own inertia + parallel axis), y axis through COM
    iyy = sum(m * (50 ** 2 + 10 ** 2) / 12 + m * (c - com) ** 2 for m, c in ((ma, 0), (mb, 50)))
    assert ms["inertia_yy_g_mm2"] == pytest.approx(iyy, rel=1e-6)
    assert load_parts(tmp_path / "design.step")[1]["density_g_cm3"] == pytest.approx(7.85)


def test_anisotropic_safety_factor_ordering(tmp_path):
    step = run_cad_script(BEAM, tmp_path).step_path
    pla = fea_measurements(step, get_material("PLA"), LC, 3.0, build_dir=(0, 0, 1))[0]      # layers stacked along the bending stress direction's plane normal
    pla_any = fea_measurements(step, get_material("PLA"), LC, 3.0)[0]                       # unknown orientation: worst case
    al = fea_measurements(step, get_material("Al6061-T6"), LC, 3.0)[0]
    sf = lambda d, k: d[f"{k}@LC1"].value
    assert sf(pla, "safety_factor_printed") <= sf(pla, "safety_factor")
    assert sf(pla_any, "safety_factor_printed") <= sf(pla, "safety_factor_printed") + 1e-9       # worst case is no better than a chosen direction
    assert sf(pla_any, "safety_factor_printed") == pytest.approx(sf(pla_any, "safety_factor") * get_material("PLA").z_strength, rel=1e-6)
    assert sf(al, "safety_factor_printed") == pytest.approx(sf(al, "safety_factor"))            # isotropic metal: identical


def test_multimaterial_fea_and_thermal_match_closed_form(tmp_path):
    step = run_cad_script(TWO, tmp_path).step_path
    parts = load_parts(step)
    al, pla = get_material("Al6061-T6"), get_material("PLA")
    ms, notes, _ = fea_measurements(step, al, LC, 2.5, parts=parts, part_mats={"a": al, "b": pla})
    I, L, L1, F = 10 * 10 ** 3 / 12, 100.0, 50.0, 5.0
    d = F / 3 * ((L ** 3 - (L - L1) ** 3) / (al.E_mpa * I) + (L - L1) ** 3 / (pla.E_mpa * I))
    assert ms["deflection_mm@LC1"].value == pytest.approx(d, rel=0.12)
    assert any("per-part safety factor" in n for n in notes)
    tc = ThermalCase("T1", fixed_temp=[{"axis": "x", "side": "min", "temp_c": 20}], heat=[{"axis": "x", "side": "max", "power_w": 0.01}])
    out, _, _ = thermal_measurements(step, al, tc, 4.0, parts=parts, part_mats={"a": al, "b": pla})
    A, k1, k2 = 100.0, al.k_w_mk * 1e-3, pla.k_w_mk * 1e-3
    R = L1 / (k1 * A) + L1 / (k2 * A)
    assert out["thermal_resistance_k_per_w@T1"].value == pytest.approx(R, rel=0.05)
    assert out["max_temp_margin_c@T1"].value == pytest.approx(pla.tmax_c - (20 + 0.01 * R), rel=0.05)    # PLA is the limiting part


def test_set_materials_is_spec_gated(tmp_path):
    spec = ProjectSpec("lid", "Al6061-T6", [], materials={"a": "Steel-1018"}, agent_chooses_material={"b": ["PLA", "PETG"]})
    st = DesignState(spec, get_material("Al6061-T6"), tmp_path)
    tb = Toolbox(st, ProjectHistory(tmp_path))
    assert "not an allowed candidate" in tb.call("set_materials", {"mapping": {"b": "Ti-6Al-4V"}})
    assert "fixed by the spec" in tb.call("set_materials", {"mapping": {"a": "PLA"}})
    assert "only for" in tb.call("set_materials", {"mapping": {"zzz": "PLA"}})
    assert "materials set" in tb.call("set_materials", {"mapping": {"b": "PETG"}})
    tb.call("set_design", {"script": TWO}); tb.call("build", {})
    m = {k: v[0].value for k, v in st.ledger.items()}
    assert m["part_mass_g@a"] == pytest.approx(50 * 100 * 7.87e-3) and m["part_mass_g@b"] == pytest.approx(50 * 100 * 1.27e-3)
    fixed = ProjectSpec("x", "PLA", [])
    assert "spec fixes" in Toolbox(DesignState(fixed, get_material("PLA"), tmp_path), ProjectHistory(tmp_path)).call("set_materials", {"mapping": {"b": "PETG"}})


def test_compare_materials_through_scripted_agent(tmp_path):
    spec = ProjectSpec("beam", "PLA", [Requirement("R1", "valid", "is_valid", "==", 1, "", 0)], [LC])
    p = Script([tool("set_design", script=BEAM), tool("build"),
                tool("compare_materials", candidates=["PLA", "Al6061-T6", "PA6-CF"], load_case="LC1"),
                tool("compare_materials", candidates=["PLA"], load_case="NOPE"), tool("finish")])
    res = run_agent(spec, p, tmp_path, max_steps=5)
    h = (tmp_path / ".oresme" / "history.jsonl").read_text()
    assert "| material |" in h and "Al6061-T6" in h and "PA6-CF" in h and "cost $ (assumed)" in h
    assert "unknown load case" in h
    assert not any(k.startswith("safety_factor") for k in res.state.ledger)             # a comparison never writes the ledger
    from oresme.agent.matcompare import compare_materials
    rows = {r["material"]: r for r in compare_materials(res.state.step, ["PLA", "Al6061-T6"], LC, None, 3.0)}
    assert rows["Al6061-T6"]["stiffness_n_per_mm"] > 10 * rows["PLA"]["stiffness_n_per_mm"]
    assert rows["Al6061-T6"]["mass_g"] == pytest.approx(10000 * 2.7e-3, rel=1e-6)


def test_material_rules_and_spec_words():
    sp = ProjectSpec("hot", "PLA", [], thermal_cases=[ThermalCase("T1")], service_temp_c=80)
    ids = {r.id for r in rules_for(sp)}
    assert {"M-TMAX/T1", "M-SVC-1"} <= ids
    from oresme.harness.validation import Measurement
    from oresme.harness.requirements import Evidence
    adv = advisories(sp, [Measurement("max_temp_c@T1", 70.0, Evidence.SIMULATED, "t")])
    assert any("P-MAT-1" in a for a in adv)
    assert any("P-MAT-2" in a for a in advisories(ProjectSpec("flex", "TPU", []), []))
    d = {"objective": "a food safe cup", "material": "PETG", "requirements": [], "materials": {"lid": "TPU95A"}, "agent_chooses_material": {"*": ["PLA", "PETG"]},
         "service_temp_c": 60}
    s = spec_from_dict(d)
    assert s.materials == {"lid": "TPU"} and s.service_temp_c == 60 and any("food safe" in m["text"] for m in s.manual_checks)


def test_multimaterial_3mf_has_per_part_objects(tmp_path):
    res = run_cad_script(TWO, tmp_path)
    from oresme.tools.multimat import export_multimaterial
    spec = {"default": "PLA", "parts": {"b": "PETG"}}
    files = export_multimaterial(res.step_path, spec, tmp_path / "out")
    z = zipfile.ZipFile(tmp_path / "out" / files["model_multimaterial.3mf"])
    model = z.read("3D/3dmodel.model").decode()
    assert model.count("<object ") == 2 and 'name="a"' in model and 'name="b"' in model
    assert 'name="PLA"' in model and 'name="PETG"' in model and "displaycolor" in model
    assert "extruder" in z.read("Metadata/Slic3r_PE_model.config").decode()
    assert (tmp_path / "out" / files["model_multimaterial.amf"]).read_text().count("<volume ") == 2
    from build123d import import_step
    labels = sorted(c.label for c in import_step(str(res.step_path)).children)
    assert labels == ["a", "b"]
