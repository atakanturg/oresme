import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from oresme.app import project as P
from oresme.app import readback
from oresme.harness.spec import specify_project
from oresme.providers.base import ProviderError
from oresme.tools.kicad import KICAD_CLI
from test_app_project import CUP, RC, SPEC, Script, tool  # noqa: F401


@pytest.fixture(autouse=True)
def no_freecad(monkeypatch):
    monkeypatch.setattr(P, "freecad_convert", lambda step, out: out.write_bytes(b"fcstd") or True)


def spec_json(reqs, **kw):
    return json.dumps({"material": "PLA", "frame_note": "Z up", "load_cases": [], "requirements": reqs, **kw})


VALID = [{"id": "R1", "text": "valid", "metric": "is_valid", "comparator": "==", "target": 1},
         {"id": "R2", "text": "single solid", "metric": "solid_count", "comparator": "==", "target": 1}]
THROUGH = {"id": "R3", "text": "has a through-hole", "metric": "through_hole", "comparator": "==", "target": 1}


# ------------------------------------------------------------------ GAP 1
def test_strict_spec_still_rejects_unknown_metric():
    with pytest.raises(ProviderError, match="unsupported metric"):
        specify_project("x", Script([spec_json(VALID + [THROUGH])]))


def test_repair_moves_unmeasurable_to_manual_checks():
    s = specify_project("x", Script([spec_json(VALID + [THROUGH], manual_checks=[{"text": "feels sturdy"}])]), repair=True)
    assert [r.id for r in s.requirements] == ["R1", "R2"]
    assert [m["text"] for m in s.manual_checks] == ["feels sturdy", "has a through-hole"]
    assert "through_hole" in s.manual_checks[1]["reason"]


def test_repair_per_load_case_without_load_case_and_bad_feature():
    bad = {"id": "R3", "text": "stiff", "metric": "deflection_mm@LC9", "comparator": "<=", "target": 1}
    with pytest.raises(ProviderError):
        specify_project("x", Script([spec_json(VALID + [bad])]))
    s = specify_project("x", Script([spec_json(VALID + [bad], features=[{"id": "H1"}])]), repair=True)
    assert len(s.manual_checks) == 2 and len(s.requirements) == 2 and s.features == []


def test_features_and_feature_metric_are_measurable():
    feat = {"id": "H1", "x": 5, "y": 5, "d": 4.2}
    reqs = VALID + [{"id": "R3", "text": "hole at corner", "metric": "feature_H1", "comparator": "==", "target": 1},
                    {"id": "R4", "text": "two holes", "metric": "hole_count", "comparator": "==", "target": 2}]
    s = specify_project("x", Script([spec_json(reqs, features=[feat])]))
    assert s.features == [{"id": "H1", "x": 5.0, "y": 5.0, "d": 4.2, "tol": 0.3, "axis": "z"}] and not s.manual_checks
    assert any(r.metric == "feature_H1" for r in s.requirements)
    # feature metric without a matching feature is unmeasurable
    s2 = specify_project("x", Script([spec_json(VALID + [reqs[2]])]), repair=True)
    assert [m["text"] for m in s2.manual_checks] == ["hole at corner"]


def test_prompt_teaches_measurable_holes():
    from oresme.harness.spec import PROJECT_PROMPT
    for w in ("hole_count", "min_hole_diameter_mm", "features", "MIN corner", "manual_checks"):
        assert w in PROJECT_PROMPT


def test_new_reports_manual_checks_and_honest_scope(tmp_path):
    spec = spec_json(VALID + [THROUGH], manual_checks=[{"text": "looks nice"}])
    events = []
    p = Script(["mechanical", spec, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    o = P.create("a cup with a through-hole", p, tmp_path, max_steps=5, no_open=True, on_event=events.append)
    rep = (o.project / "REPORT.md").read_text()
    assert "## Manual checks (not verified by software)" in rep and "has a through-hole" in rep and "looks nice" in rep
    assert "Nothing you asked for could be measured" in rep
    assert "Manual checks (NOT verified by software" in o.summary and "has a through-hole" in o.summary
    assert "nothing you asked for could be measured" in o.summary
    assert any("cannot be measured" in e for e in events)
    assert o.result.delivered
    assert "Manual checks" in p.seen[2][1].content   # the design agent is told about them too


def test_measurable_project_has_no_manual_section(tmp_path):
    p = Script(["mechanical", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    o = P.create("cup", p, tmp_path, max_steps=5, no_open=True)
    rep = (o.project / "REPORT.md").read_text()
    assert "Manual checks" not in rep and "Manual checks" not in o.summary


# ------------------------------------------------------------------ GAP 2: KiCad
def netlist_xml(comps, nets):
    root = ET.Element("export")
    c = ET.SubElement(root, "components")
    for ref, lib, part, val in comps:
        e = ET.SubElement(c, "comp", ref=ref)
        ET.SubElement(e, "value").text = val
        ET.SubElement(e, "libsource", lib=lib, part=part)
    n = ET.SubElement(root, "nets")
    for name, pins in nets.items():
        ne = ET.SubElement(n, "net", name=name)
        for pr in pins:
            ref, _, pin = pr.partition(".")
            ET.SubElement(ne, "node", ref=ref, pin=pin)
    return root


EDITED = netlist_xml([("V1", "Simulation_SPICE", "VDC", "AC 1"), ("R1", "Device", "R", "2k"), ("C1", "Device", "C", "159.155n"),
                      ("#FLG01", "power", "PWR_FLAG", "PWR_FLAG")],
                     {"/IN": ["V1.1", "R1.1"], "/OUT": ["R1.2", "C1.1"], "GND": ["V1.2", "C1.2", "#FLG01.1"], "unconnected-(R9-Pad1)": []})


def test_circuit_from_netlist_maps_back():
    d, notes = readback.circuit_from_root(EDITED, {"analysis": [".ac dec 5 1 1k"], "probes": {"ac": ["OUT", "GONE"]}})
    c = d["circuit"]
    assert {p["ref"]: (p["lib"], p["value"]) for p in c["parts"]}["R1"] == ("Device:R", "2k")
    assert c["nets"]["OUT"] == ["C1.1", "R1.2"] and c["power_flags"] == ["GND"]
    assert d["analysis"] == [".ac dec 5 1 1k"] and any("GONE" in n for n in notes)


def test_unsupported_part_gives_clear_message():
    bad = netlist_xml([("U1", "Amplifier_Operational", "LM358", "LM358")], {"A": ["U1.1"]})
    with pytest.raises(readback.ReadbackError, match=r"U1 \(Amplifier_Operational:LM358"):
        readback.circuit_from_root(bad)
    badpin = netlist_xml([("R1", "Device", "R", "1k")], {"A": ["R1.7"]})
    with pytest.raises(readback.ReadbackError, match="does not map"):
        readback.circuit_from_root(badpin)


def elec_project(tmp_path):
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 20 10 1meg"], probes={"ac": ["OUT"]}),
                tool("erc"), tool("simulate"), tool("finish")])
    return P.create("an RC low-pass filter", p, tmp_path, discipline="electronics", max_steps=4, no_open=True).project


def test_edit_reads_back_saved_schematic(tmp_path, monkeypatch):
    d = elec_project(tmp_path)
    sch = d / f"{d.name}.kicad_sch"
    mine = sch.read_text() + "\n; my hand edit\n"
    sch.write_text(mine)
    monkeypatch.setattr(readback, "kicad_netlist_root", lambda path: EDITED)
    seen = {}
    real = readback.design_from_schematic
    monkeypatch.setattr(P.readback, "design_from_schematic", lambda s, prev: seen.setdefault("prev", prev) and real(s, prev))
    new = json.loads(json.dumps(json.loads((d / "design.json").read_text())["circuit"]))
    p = Script([tool("set_circuit", circuit=new, analysis=[".ac dec 20 10 1meg"], probes={"ac": ["OUT"]}),
                tool("erc"), tool("simulate"), tool("finish")])
    events = []
    o = P.edit(d, "halve the cutoff", p, max_steps=4, on_event=events.append, no_open=True)
    ctx = p.seen[0][1].content
    assert '"value": "2k"' in ctx or '"2k"' in ctx            # the agent starts from the user's R value
    assert any("rebuilt from KiCad's netlist" in e for e in events)
    h = next((d / "history").iterdir())
    assert (h / f"{d.name}.kicad_sch").read_text() == mine      # hand edit archived, never silently lost
    assert "Hand edits" in o.summary and "rebuilt from KiCad" in (d / "REPORT.md").read_text()


def test_edit_with_unsupported_part_does_not_crash(tmp_path, monkeypatch):
    d = elec_project(tmp_path)
    sch = d / f"{d.name}.kicad_sch"
    sch.write_text(sch.read_text() + "\n; edited\n")
    monkeypatch.setattr(readback, "kicad_netlist_root",
                        lambda path: netlist_xml([("U1", "Amplifier_Operational", "LM358", "LM358")], {"A": ["U1.1"]}))
    p = Script([tool("set_circuit", circuit=RC, analysis=[".ac dec 20 10 1meg"], probes={"ac": ["OUT"]}),
                tool("erc"), tool("simulate"), tool("finish")])
    events = []
    P.edit(d, "x", p, max_steps=4, on_event=events.append, no_open=True)
    assert any("could not read your KiCad edits back" in e and "LM358" in e for e in events)
    assert next((d / "history").iterdir()).joinpath(f"{d.name}.kicad_sch").exists()


def test_edit_kicad_cli_failure_does_not_crash(tmp_path, monkeypatch):
    d = elec_project(tmp_path)
    sch = d / f"{d.name}.kicad_sch"
    sch.write_text(sch.read_text() + "\n; edited\n")
    from oresme.tools.kicad import KicadError
    def boom(path): raise KicadError("kicad-cli exploded")
    monkeypatch.setattr(readback, "kicad_netlist_root", boom)
    msg = []
    p = Script([tool("set_circuit", circuit=RC, analysis=[], probes={}), tool("erc"), tool("finish")])
    P.edit(d, "x", p, max_steps=3, on_event=msg.append, no_open=True)
    assert any("exploded" in m for m in msg)


@pytest.mark.skipif(not Path(KICAD_CLI).is_file(), reason="needs KiCad")
def test_real_kicad_roundtrip(tmp_path):
    d = elec_project(tmp_path)
    design, _ = readback.design_from_schematic(d / f"{d.name}.kicad_sch", json.loads((d / "design.json").read_text()))
    got = {p["ref"]: (p["lib"], p["value"]) for p in design["circuit"]["parts"]}
    assert got == {p["ref"]: (p["lib"], p["value"]) for p in RC["parts"]}
    assert {k: sorted(v) for k, v in design["circuit"]["nets"].items()} == {k: sorted(v) for k, v in RC["nets"].items()}


# ------------------------------------------------------------------ GAP 2: FreeCAD
def mech_project(tmp_path):
    p = Script(["mechanical", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    return P.create("a cup 40 mm wide", p, tmp_path, max_steps=5, no_open=True).project


def fat_step(tmp_path):
    from oresme.tools.cad import run_cad_script
    return run_cad_script(CUP.replace("Cylinder(20, 50)", "Cylinder(30, 50)").replace("20 - t", "30 - t").replace('P["wall"]', "2"),
                          tmp_path / "fat").step_path


def test_edit_after_step_change_uses_step_as_base(tmp_path):
    d = mech_project(tmp_path)
    mine = fat_step(tmp_path).read_bytes()
    (d / "design.step").write_bytes(mine)
    base = {}
    class Seq(Script):
        def complete(self, m):
            if len(self.seen) == 1:                # agent's first turn: learn the base path from the context
                import re
                base["p"] = re.search(r"STEP file (\S+)", m[1].content).group(1)
                self.r[0] = tool("set_design", script=f"from build123d import *\nresult = import_step({base['p']!r})\n", params={})
            return super().complete(m)
    p = Seq([SPEC, "placeholder", tool("build"), tool("finish")])
    events = []
    o = P.edit(d, "keep as is", p, max_steps=4, on_event=lambda e: (events.append(e), print(e)), no_open=True)
    assert "no longer purely parametric" in " ".join(events)
    assert "import_step(" in (d / "design.py").read_text()
    assert open(base["p"], "rb").read() == mine
    hist = next((d / "history").iterdir())
    assert (hist / "design.step").read_bytes() == mine          # the user's hand edit is archived, not lost
    assert "no longer purely parametric" in (d / "REPORT.md").read_text() and "Hand edits" in o.summary


def test_edit_after_fcstd_change_exports_step(tmp_path, monkeypatch):
    d = mech_project(tmp_path)
    mine = fat_step(tmp_path).read_bytes()
    (d / "design.FCStd").write_bytes(b"user saved in FreeCAD")
    monkeypatch.setattr(P, "freecad_export_step", lambda f, out: out.write_bytes(mine) or True)
    p = Script([SPEC, tool("set_design", script="raise SystemExit(1)", params={}), tool("build"), tool("status")])
    events = []
    with pytest.raises(P.AppError):
        P.edit(d, "x", p, max_steps=3, on_event=events.append, no_open=True)
    assert "import_step" in p.seen[1][1].content and "no longer purely parametric" in " ".join(events)
    assert (d / "design.FCStd").read_bytes() == b"user saved in FreeCAD"      # untouched on failure


def test_fcstd_export_failure_falls_back_with_message(tmp_path, monkeypatch):
    d = mech_project(tmp_path)
    (d / "design.FCStd").write_bytes(b"user")
    monkeypatch.setattr(P, "freecad_export_step", lambda f, out: False)
    p = Script([SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    events = []
    P.edit(d, "x", p, max_steps=4, on_event=events.append, no_open=True)
    assert any("could not export your edited design.FCStd" in e for e in events)
    assert next((d / "history").iterdir()).joinpath("design.FCStd").read_bytes() == b"user"
