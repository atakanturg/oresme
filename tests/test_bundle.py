import json

import pytest

from oresme import bundle, registry


def proj(tmp_path):
    p = tmp_path / "proj"
    (p / "export").mkdir(parents=True)
    (p / "export" / "model.step").write_text("STEP")
    (p / "export" / "model.glb").write_bytes(b"glTF")
    (p / "export" / "BOM.csv").write_text("part,qty,material,standard\nbolt,4,Steel,M3\n")
    (p / "parts.json").write_text("[]")
    (p / "checks.json").write_text('{"valid": true}')
    return p


def test_assemble_and_verify(tmp_path):
    m = bundle.assemble(proj(tmp_path), tmp_path / "b", id="demo", title="Demo")
    assert m["evidence_class"] == "modelled" and not m["built"] and not m["measured"]
    parts = [x["part"] for x in m["missing"]]
    assert "firmware/" in parts and "electronics/" in parts            # absent things are listed, not faked
    assert not (tmp_path / "b" / "firmware").exists()
    assert m["license"] == "CERN-OHL-P-2.0" == bundle.DEFAULT_LICENSE
    assert "CERN-OHL-P-2.0" in (tmp_path / "b" / "LICENSE.md").read_text()
    assert registry.validate(json.loads((tmp_path / "b" / "manifest.json").read_text())) == []
    assert bundle.verify(tmp_path / "b") == []
    rows = (tmp_path / "b" / "BOM.csv").read_text()
    assert "UNVERIFIED" in rows and "UNSOURCED" in rows
    assert "GENERATED TEMPLATE" in (tmp_path / "b" / "test_plan" / "TEST_PLAN.md").read_text()


def test_refuses_nonempty_out(tmp_path):
    (tmp_path / "o").mkdir(); (tmp_path / "o" / "x").write_text("1")
    with pytest.raises(FileExistsError):
        bundle.assemble(proj(tmp_path), tmp_path / "o")


def _b(tmp_path):
    bundle.assemble(proj(tmp_path), tmp_path / "b", id="demo")
    return tmp_path / "b"


def test_verify_detects_tamper_and_extras(tmp_path):
    b = _b(tmp_path)
    (b / "cad" / "model.step").write_text("TAMPERED")
    (b / "extra.txt").write_text("x")
    e = bundle.verify(b)
    assert any("hash mismatch: cad/model.step" in x for x in e) and any("unlisted file" in x for x in e)


def test_verify_rejects_overclaims(tmp_path):
    b = _b(tmp_path)
    mf = json.loads((b / "manifest.json").read_text())
    mf.update(evidence_class="bench-tested", gates_passed=["geometry", "simulation", "physical-test"], built=True, measured=True)
    (b / "manifest.json").write_text(json.dumps(mf))
    assert any("test_plan/results" in x for x in bundle.verify(b))      # claims bench-tested with no results files
    b2 = _b(tmp_path / "x")
    (b2 / "README.md").write_text("# T\nThis design is bench-tested and works.\n")
    mf = json.loads((b2 / "manifest.json").read_text())
    bundle.finalize(b2, mf)
    assert any("README.md:2" in x for x in bundle.verify(b2))


def test_verify_rejects_faked_missing_and_bom(tmp_path):
    b = _b(tmp_path)
    mf = json.loads((b / "manifest.json").read_text())
    mf["missing"] = [x for x in mf["missing"] if x["part"] != "firmware/"]
    (b / "manifest.json").write_text(json.dumps(mf))
    assert any("firmware/ is empty but not listed" in x for x in bundle.verify(b))
    b3 = _b(tmp_path / "y")
    (b3 / "BOM.csv").write_text("part,qty,material,standard,source,datasheet,derating,status\nbolt,4,Steel,M3,UNSOURCED,,n/a,VERIFIED\n")
    bundle.finalize(b3, json.loads((b3 / "manifest.json").read_text()))
    assert any("VERIFIED without source" in x for x in bundle.verify(b3))


def test_cli_version_and_gallery(tmp_path, capsys):
    from oresme.cli import main
    assert main(["--version"]) == 0 and "oresme" in capsys.readouterr().out
    reg = tmp_path / "reg"; reg.mkdir()
    bundle.assemble(proj(tmp_path), reg / "demo", id="demo", title="Demo")
    assert main(["gallery", "build", str(reg), "--out", str(tmp_path / "g")]) == 0
    page = (tmp_path / "g" / "designs" / "demo.html").read_text()
    assert "data:model/gltf-binary;base64," in page and "NOT proven" in page
