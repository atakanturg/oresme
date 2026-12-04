from types import SimpleNamespace

from oresme.agent.compact import compact_docs


def test_compact_electronics_protocol_does_not_embed_a_solution():
    spec = SimpleNamespace(discipline="electronics", objective="DRV8871 motor driver")
    text = compact_docs(spec)
    assert len(text) < 4500
    assert '"tool":"NAME","arguments_json"' in text
    assert "set_circuit" in text and "verify {}" in text and "status {}" in text and "finish {}" in text
    assert "pkg?,vr?" in text and "separate fields" in text
    assert "fixture" in text and "Never add or rename fixture parts" in text
    assert "Driver_Motor:DRV8871DDA" in text and "4=ILIM" in text
    assert "R1\"" not in text and "10k" not in text


def test_compact_cad_protocol_names_spec_cases_and_mech_contract():
    spec = SimpleNamespace(discipline="mechanical", objective="linkage", load_cases=[SimpleNamespace(id="LC_A")],
                           motion_cases=[SimpleNamespace(id="MOVE_A")])
    text = compact_docs(spec)
    assert len(text) < 4500
    assert "set_design {script,params}" in text and "parameter dict P" in text
    assert 'assign the final Shape to result' in text and "stable meaningful labels" in text
    assert 'MECH in the script' in text and '"joints"' in text and '"drive"' in text
    assert "fea {load_case}" in text and "LC_A" in text
    assert "mechanism_check {case}" in text and "MOVE_A" in text
    assert "verify {}" in text and "finish {}" in text
