"""Design registry: manifest schema + validator + static gallery builder.

A registry is a directory; each design is a subdirectory with `manifest.json` (+ optional preview.png/model.glb/README.md).
Evidence classes are ordered; a manifest may not claim a class its `gates_passed` cannot support, and it must list
`unproven` (never empty). Honesty is enforced by the validator, not by convention.
"""
from __future__ import annotations

import base64
import html
import json
import re
import shutil
from pathlib import Path

SCHEMA_VERSION = 1
EVIDENCE = ["concept", "modelled", "simulated", "bench-tested", "field-proven"]   # ascending
# minimum gates needed for each class
REQUIRED_GATES = {"concept": [], "modelled": ["geometry"], "simulated": ["geometry", "simulation"],
                  "bench-tested": ["geometry", "simulation", "physical-test"], "field-proven": ["geometry", "simulation", "physical-test", "field-report"]}
FIELDS = ("schema", "id", "title", "author", "license", "evidence_class", "harness_version", "harness_hash",
          "gates_passed", "unproven", "built", "measured")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
HASH_RE = re.compile(r"^[0-9a-f]{7,64}$")


def validate(m: dict) -> list[str]:
    """Return a list of problems (empty = valid)."""
    e = []
    if not isinstance(m, dict):
        return ["manifest must be a JSON object"]
    for f in FIELDS:
        if f not in m:
            e.append(f"missing field: {f}")
    if e:
        return e
    if m["schema"] != SCHEMA_VERSION:
        e.append(f"schema must be {SCHEMA_VERSION}")
    if not (isinstance(m["id"], str) and ID_RE.match(m["id"])):
        e.append("id must match [a-z0-9][a-z0-9._-]{1,63}")
    if not (isinstance(m["title"], str) and m["title"].strip()):
        e.append("title must be non-empty")
    if not (isinstance(m["license"], str) and m["license"].strip()):
        e.append("license (SPDX id) required")
    if m["evidence_class"] not in EVIDENCE:
        e.append(f"evidence_class must be one of {EVIDENCE}")
    if not (isinstance(m["harness_hash"], str) and HASH_RE.match(m["harness_hash"])):
        e.append("harness_hash must be a hex commit/content hash")
    if not (isinstance(m["harness_version"], str) and m["harness_version"]):
        e.append("harness_version required")
    g = m["gates_passed"]
    if not (isinstance(g, list) and all(isinstance(x, str) for x in g)):
        e.append("gates_passed must be a list of strings")
        g = []
    u = m["unproven"]
    if not (isinstance(u, list) and u and all(isinstance(x, str) and x.strip() for x in u)):
        e.append("unproven must be a non-empty list: state what is NOT established")
    for k in ("built", "measured"):
        if not isinstance(m[k], bool):
            e.append(f"{k} must be true/false")
    ec = m["evidence_class"]
    if ec in REQUIRED_GATES:
        miss = [x for x in REQUIRED_GATES[ec] if x not in g]
        if miss:
            e.append(f"evidence_class '{ec}' requires gates {miss}")
        if EVIDENCE.index(ec) >= 3 and not (m["built"] and m["measured"]):
            e.append(f"evidence_class '{ec}' requires built=true and measured=true")
        if EVIDENCE.index(ec) < 3 and m["measured"]:
            e.append("measured=true requires evidence_class bench-tested or higher")
    return e


def load_registry(root: Path) -> tuple[list[dict], dict[str, list[str]]]:
    """(valid manifests with `_dir`, {dir name: problems})."""
    ok, bad, seen = [], {}, set()
    for d in sorted(p for p in Path(root).iterdir() if p.is_dir()):
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text())
        except json.JSONDecodeError as ex:
            bad[d.name] = [f"invalid JSON: {ex}"]
            continue
        errs = validate(m)
        if not errs and m["id"] in seen:
            errs = [f"duplicate id {m['id']}"]
        if errs:
            bad[d.name] = errs
        else:
            seen.add(m["id"])
            ok.append({**m, "_dir": d})
    return ok, bad


CSS = ("body{margin:0;background:#0d0f14;color:#e8ecf2;font:15px/1.45 system-ui}main{max-width:1200px;margin:auto;padding:24px}"
       ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px}.card{background:#161a22;border:1px solid #2a313d;border-radius:12px;padding:14px}"
       ".b{font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px;border:1px solid;margin-right:6px;display:inline-block}"
       ".ok{color:#5fd39a;border-color:#2f7d5b}.no{color:#f2c56b;border-color:#7d6a2f}.r{color:#ff7a7a;border-color:#7a2f2f}img{width:100%;border-radius:8px}small{color:#8d97a8}")


VIEWER_JS = Path(__file__).parent / "app" / "static" / "model-viewer.min.js"


def _detail(m: dict, out: Path) -> bool:
    """Per-design page for bundles. GLB is inlined as a data: URI and the viewer script inlined, so it works from file:// (no fetch/CORS)."""
    d: Path = m["_dir"]
    if "files" not in m:
        return False
    e = html.escape
    glb = d / "renders" / "model.glb"
    viewer = ""
    if glb.exists() and VIEWER_JS.exists():
        uri = "data:model/gltf-binary;base64," + base64.b64encode(glb.read_bytes()).decode()
        viewer = (f'<script type="module">{VIEWER_JS.read_text()}</script><model-viewer src="{uri}" camera-controls auto-rotate shadow-intensity="1" exposure="1.1" '
                  'style="width:100%;height:480px;background:#1a2430;border-radius:8px"></model-viewer>')
    elif (d / "renders" / "contact_sheet.png").exists():
        viewer = '<img src="../assets/%s-contact_sheet.png" alt="renders">' % e(m["id"])
    miss = "".join(f"<li><b>{e(x['part'])}</b>: {e(x['reason'])}</li>" for x in m.get("missing", []))
    proven = "".join(f"<li>[{e(p['class'])}] {e(p['claim'])}</li>" for p in m.get("proven", []))
    un = "".join(f"<li>{e(x)}</li>" for x in m["unproven"])
    (out / "designs").mkdir(exist_ok=True)
    dst = out / "files" / m["id"]
    for k in m["files"]:
        if k.startswith("renders/contact") or k in ("README.md", "BOM.csv", "manifest.json", "test_plan/TEST_PLAN.md") or k.startswith(("print/PRINT", "sim/REPORT")):
            (dst / k).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d / k, dst / k)
    files = "".join(f'<li>{"<a href=../files/%s/%s>%s</a>" % (e(m["id"]), e(k), e(k)) if (dst / k).exists() else e(k)} <small>{v["bytes"] // 1024} KB</small></li>' for k, v in sorted(m["files"].items()))
    page = (f'<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{e(m["title"])}</title><style>{CSS}'
            f'li{{margin:2px 0}}a{{color:#7cb2ff}}</style><main><p><a href="../index.html">back to registry</a></p><h1>{e(m["title"])}</h1>'
            f'<p><b>{e(m["evidence_class"])}</b> - built: {m["built"]} - measured: {m["measured"]} - harness {e(m["harness_version"])} ({e(m["harness_hash"][:10])}) - license {e(m["license"])}</p>'
            f'{viewer}<h2>Proven (software evidence only)</h2><ul>{proven or "<li>nothing beyond file existence</li>"}</ul><h2>NOT proven</h2><ul>{un}</ul>'
            f'<h2>Missing / omitted</h2><ul>{miss or "<li>none</li>"}</ul><h2>Files (hash-listed in manifest.json)</h2><ul>{files}</ul></main>')
    (out / "designs" / f"{m['id']}.html").write_text(page)
    return True


def _card(m: dict, out: Path) -> str:
    d: Path = m["_dir"]
    e = html.escape
    img = ""
    for n in ("renders/contact_sheet.png", "renders/preview_iso.png", "preview.png", "preview.jpg"):
        if (d / n).exists():
            (out / "assets").mkdir(exist_ok=True)
            fn = f"{m['id']}-{Path(n).name}"
            (out / "assets" / fn).write_bytes((d / n).read_bytes())
            img = f'<img src="assets/{e(fn)}" loading="lazy" alt="{e(m["title"])}">'
            break
    badges = (f'<span class="b {"ok" if m["built"] else "r"}">{"built" if m["built"] else "NOT BUILT"}</span>'
              f'<span class="b {"ok" if m["measured"] else "r"}">{"measured" if m["measured"] else "NOT MEASURED"}</span>'
              + "".join(f'<span class="b ok">{e(g)}</span>' for g in m["gates_passed"]))
    un = "".join(f"<li>{e(x)}</li>" for x in m["unproven"])
    link = f'<p><a href="designs/{e(m["id"])}.html">open design page (3D viewer, files, test plan)</a></p>' if _detail(m, out) else ""
    return (f'<article class="card"><h3>{e(m["title"])}</h3><p><b>{e(m["evidence_class"])}</b></p>{badges}{img}<p><small>{e(m["author"])} - {e(m["license"])} - '
            f'harness {e(m["harness_version"])} ({e(m["harness_hash"][:10])})</small></p>{link}<details open><summary>Unproven</summary><ul>{un}</ul></details></article>')


def build_gallery(root: Path, out: Path) -> Path:
    """Static, self-contained site: designs grouped by evidence class (highest first); invalid manifests listed, never hidden."""
    root, out = Path(root), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    ok, bad = load_registry(root)
    secs = []
    for ec in reversed(EVIDENCE):
        ms = [m for m in ok if m["evidence_class"] == ec]
        if ms:
            secs.append(f"<h2>{html.escape(ec)} ({len(ms)})</h2><div class=grid>{''.join(_card(m, out) for m in ms)}</div>")
    if bad:
        secs.append("<h2>Rejected manifests</h2><ul>" + "".join(f"<li>{html.escape(k)}: {html.escape('; '.join(v))}</li>" for k, v in bad.items()) + "</ul>")
    hv = sorted({m["harness_version"] for m in ok})
    page = (f'<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Oresme registry</title>'
            f"<style>{CSS}</style><main><h1>Oresme design registry</h1><p><small>{len(ok)} designs, {len(bad)} rejected. Harness versions: "
            f"{html.escape(', '.join(hv) or 'none')}. Tiers are claims checked by the manifest validator, not endorsements.</small></p>{''.join(secs)}</main>")
    idx = out / "index.html"
    idx.write_text(page)
    return idx


def main(argv: list[str]) -> int:
    """oresme registry validate <dir> | oresme gallery build <dir> --out <dir>"""
    import argparse
    ap = argparse.ArgumentParser(prog="oresme registry")
    ap.add_argument("action", choices=["validate", "build"])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--out", type=Path, default=Path("registry-gallery"))
    a = ap.parse_args(argv)
    if a.action == "validate":
        ok, bad = load_registry(a.dir)
        for k, v in bad.items():
            print(f"INVALID {k}: " + "; ".join(v))
        print(f"{len(ok)} valid, {len(bad)} invalid")
        return 1 if bad else 0
    print(build_gallery(a.dir, a.out))
    return 0
