import importlib.util
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from oresme import registry

REPO = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location("mra", Path(__file__).parent.parent / "scripts" / "make_release_assets.py")
mra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mra)


def mk(root, id):
    d = root / id
    (d / "renders").mkdir(parents=True)
    (d / "renders" / "preview_iso.png").write_bytes(b"png")
    (d / "renders" / "model.glb").write_bytes(b"glTF")
    m = {"schema": 1, "id": id, "title": "T " + id, "author": "a", "license": "CERN-OHL-P-2.0", "evidence_class": "concept",
         "harness_version": "0.0.1", "harness_hash": "abcdef1234", "gates_passed": [], "unproven": ["x"], "built": False, "measured": False}
    (d / "manifest.json").write_text(json.dumps(m))


@pytest.mark.skipif(not (REPO / "registry").is_dir(), reason="the registry gallery is not in this checkout")
def test_build_index_and_archives(tmp_path):
    reg = tmp_path / "reg"
    mk(reg, "demo-a"); mk(reg, "demo-b")
    out = tmp_path / "out"
    idx = mra.build(reg, out)
    assert [e["id"] for e in idx["designs"]] == ["demo-a", "demo-b"]
    e = idx["designs"][0]
    assert e["sha256"] == mra.sha256(out / "demo-a.tar.gz") and e["size"] == (out / "demo-a.tar.gz").stat().st_size
    assert e["preview_png"] == "demo-a/renders/preview_iso.png" and e["glb"] == "demo-a/renders/model.glb"
    assert "demo-a/manifest.json" in tarfile.open(out / "demo-a.tar.gz").getnames()
    assert json.loads((reg / "index.json").read_text()) == idx
    first = e["sha256"]
    assert mra.build(reg, out)["designs"][0]["sha256"] == first      # deterministic
    assert registry.main(["validate", str(reg)]) == 0                # index.json does not break validation


@pytest.mark.skipif(not (REPO / "site").is_dir(), reason="the website is not in this checkout")
def test_site_release_separates_preview_and_public_search_metadata(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "build_site_release.py"
    preview, public = tmp_path / "preview", tmp_path / "public"
    command = [sys.executable, str(script), "--out"]
    subprocess.run([*command, str(preview)], check=True)
    subprocess.run([*command, str(public), "--site-url", "https://oresme.example"], check=True)

    assert 'content="noindex, follow"' in (preview / "index.html").read_text()
    assert not (preview / "sitemap.xml").exists()
    home = (public / "index.html").read_text()
    source_title = re.search(r"<title>.*?</title>", (script.parents[1] / "site" / "index.html").read_text()).group(0)
    assert source_title in home and "noindex" not in home   # the public page keeps the source title
    assert '<link rel="canonical" href="https://oresme.example/">' in home
    assert '"@type": "WebSite", "name": "Oresme"' in home
    assert "Content-Security-Policy" in home
    assert '<link rel="canonical" href="https://oresme.example/docs/outputs/">' in (public / "docs/outputs/index.html").read_text()
    urls = ElementTree.parse(public / "sitemap.xml").findall(".//{*}loc")
    assert {node.text for node in urls} == {
        "https://oresme.example/", "https://oresme.example/docs/", "https://oresme.example/docs/getting-started/",
        "https://oresme.example/docs/outputs/", "https://oresme.example/privacy/", "https://oresme.example/docs/how-it-works/",
        "https://oresme.example/docs/tools/", "https://oresme.example/docs/faq/", "https://oresme.example/docs/licence/",
    }
    assert "Sitemap: https://oresme.example/sitemap.xml" in (public / "robots.txt").read_text()
    rejected = subprocess.run([*command, str(tmp_path / "bad"), "--site-url", "https://example.com/a/b/"], capture_output=True)
    assert rejected.returncode == 1 and not (tmp_path / "bad").exists()
