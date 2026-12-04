"""`oresme gallery`: one self-contained folder with an index.html showing every project - interactive 3-D viewer (coloured PBR GLB)
for parts, studio renders, motion, schematic for circuits, status, report and download links to the exported files.
A card whose export failed is marked FAILED with the reason; it is never blank."""
from __future__ import annotations

import base64
import html
import shutil
from pathlib import Path

from oresme.export import export_project

from . import project as P

CSS = """
:root{color-scheme:dark;--bg:#0d0f14;--card:#161a22;--card2:#1d222c;--line:#2a313d;--fg:#e8ecf2;--mute:#8d97a8;--acc:#7cb2ff;--ok:#5fd39a;--bad:#ff7a7a;--warn:#f2c56b}
*{box-sizing:border-box}
body{font:15px/1.45 -apple-system,BlinkMacSystemFont,"Inter","Segoe UI",system-ui,sans-serif;margin:0;background:radial-gradient(1200px 600px at 20% -10%,#1a2233,var(--bg));color:var(--fg);min-height:100vh}
header{padding:32px 36px 12px;max-width:1500px;margin:0 auto}
h1{margin:0;font-size:26px;letter-spacing:-.02em}header p{color:var(--mute);margin:6px 0 0;max-width:780px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(520px,1fr));gap:22px;align-items:start;padding:20px 36px 48px;max-width:1500px;margin:0 auto}
.card{background:linear-gradient(180deg,var(--card),#12151c);border:1px solid var(--line);border-radius:14px;padding:16px;box-shadow:0 8px 30px #0006}
.card.failed{border-color:#7a2f2f;background:linear-gradient(180deg,#2a1618,#161015)}
.card h2{font-size:16px;margin:0 0 6px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;word-break:break-all}
.req{color:var(--mute);font-size:13px;margin:0 0 12px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.badge{font-size:11px;font-weight:600;padding:2px 9px;border-radius:99px;border:1px solid;letter-spacing:.02em;white-space:nowrap}
.b-ok{color:var(--ok);border-color:#2f7d5b;background:#12281f}.b-no{color:var(--warn);border-color:#7d6a2f;background:#2a2412}
.b-fail{color:#fff;border-color:#c24b4b;background:#a93232}.b-show{color:var(--acc);border-color:#2f4f7d;background:#121e2e}
.stage{position:relative;border-radius:10px;overflow:hidden;background:linear-gradient(180deg,#aab7c8,#f4f6f9)}
.stage>*{display:none;width:100%;height:380px;object-fit:contain;border:0}
.stage>.on{display:block}
.stage model-viewer{background:linear-gradient(180deg,#9fb0c6 0%,#e9eef5 70%,#f6f8fb 100%);--poster-color:transparent}
.stage img.sch{background:#fff}
.tabs{display:flex;gap:6px;margin:10px 0 0;flex-wrap:wrap}
.tabs button{background:var(--card2);color:var(--mute);border:1px solid var(--line);border-radius:8px;padding:5px 12px;font:inherit;font-size:12px;cursor:pointer}
.tabs button.on,.tabs button:hover{color:var(--fg);border-color:var(--acc)}
.dl{margin-top:12px;font-size:12px;display:flex;flex-wrap:wrap;gap:4px 12px}
a{color:var(--acc);text-decoration:none}a:hover{text-decoration:underline}
.err{padding:18px;color:#ffb4b4;font-size:13px;background:#2a1618;border-radius:8px;white-space:pre-wrap;word-break:break-word}
.hint{color:var(--mute);font-size:11px;margin-top:6px}
"""
JS = """document.querySelectorAll('.card').forEach(c=>{const t=[...c.querySelectorAll('.tabs button')],v=[...c.querySelectorAll('.stage>*')];
t.forEach((b,i)=>b.onclick=()=>{t.forEach(x=>x.classList.remove('on'));v.forEach(x=>x.classList.remove('on'));b.classList.add('on');v[i].classList.add('on')});});"""

VIEWS = (("preview_iso.png", "Hero"), ("preview_side.png", "Front"), ("preview_cut.png", "Cutaway"), ("preview_exploded.png", "Exploded"),
         ("motion.gif", "Motion"), ("motion_strip.png", "Motion strip"))


def _failed(d: Path, why: str) -> str:
    return (f'<div class="card failed"><h2>{html.escape(d.name)} <span class="badge b-fail">FAILED</span></h2>'
            f'<div class="err">Export failed: {html.escape(why)[:600]}</div></div>')


def _card(d: Path, row: dict, out: Path) -> str:
    dest = out / d.name
    dest.mkdir(parents=True, exist_ok=True)
    try:
        res = export_project(d, dest / "export")
    except Exception as e:
        return _failed(d, f"{type(e).__name__}: {e}")
    ex = dest / "export"
    ok = row["delivered"]
    badge = ('<span class="badge b-show">showpiece: validity + interference only</span>' if ok is None else
             '<span class="badge b-ok">verified (see report for scope)</span>' if ok else '<span class="badge b-no">NOT verified</span>')
    for doc in ("REPORT.md", "README.md"):
        if (d / doc).exists():
            shutil.copy(d / doc, dest / doc)
    failures = {k: v["error"] for k, v in res["files"].items() if isinstance(v, dict)}
    views, labels = [], []
    if res["discipline"] == "mechanical":
        glb = ex / "model.glb"
        if glb.exists() and glb.stat().st_size:
            uri = "data:model/gltf-binary;base64," + base64.b64encode(glb.read_bytes()).decode()
            views.append(f'<model-viewer class="@C@" src="{uri}" camera-controls auto-rotate auto-rotate-delay="2500" interaction-prompt="auto" '
                         'shadow-intensity="1.2" shadow-softness="1" exposure="0.75" environment-image="neutral" tone-mapping="neutral" camera-orbit="35deg 70deg auto" field-of-view="22deg"></model-viewer>')
            labels.append("3D (drag)")
        for f, lab in VIEWS:
            if (ex / f).exists():
                views.append(f'<img class="sch @C@" loading="lazy" src="{d.name}/export/{f}" alt="{lab}">')
                labels.append(lab)
    else:
        svgs = sorted((ex / "svg").glob("*.svg")) if (ex / "svg").exists() else []
        for b in ("board_iso.png", "board_top.png"):
            if (ex / b).exists():
                views.append(f'<img class="sch @C@" src="{d.name}/export/{b}">'); labels.append("PCB")
                break
        if svgs:
            views.append(f'<img class="sch @C@" src="{d.name}/export/svg/{svgs[0].name}">'); labels.append("Schematic")
    if not views:
        return _failed(d, "no preview could be produced. " + ("; ".join(f"{k}: {v}" for k, v in list(failures.items())[:4]) or "export wrote no viewable file"))
    views = [v.replace("@C@", "on" if i == 0 else "") for i, v in enumerate(views)]
    tabs = "".join(f'<button class="{"on" if i == 0 else ""}">{html.escape(l)}</button>' for i, l in enumerate(labels))
    note = (f'<div class="hint">{len(failures)} export format(s) failed: {html.escape(", ".join(sorted(failures)))} (see EXPORTS.md)</div>' if failures else "")
    links = "".join(f'<a href="{d.name}/export/{f.name}">{f.name}</a>' for f in sorted(ex.iterdir()) if f.is_file())
    rep = "REPORT.md" if (dest / "REPORT.md").exists() else "README.md"
    rep_link = f'<a href="{d.name}/{rep}"><b>{rep}</b></a>' if (dest / rep).exists() else ""
    return (f'<div class="card"><h2>{html.escape(d.name)} {badge}</h2><p class="req">{html.escape(row["request"][:300])}</p>'
            f'<div class="stage">{"".join(views)}</div><div class="tabs">{tabs}</div>{note}<div class="dl">{rep_link}{links}</div></div>')


def build_gallery(parent: Path, out: Path, extra: list[Path] | None = None) -> Path:
    """`extra` folders hold hand-authored showpieces (no Oresme run behind them); they are labelled as such."""
    out.mkdir(parents=True, exist_ok=True)
    cards = [_card(parent / r["name"], r, out) for r in P.list_projects(parent)]
    for ex in extra or []:
        for d in sorted(x for x in ex.iterdir() if (x / "design.py").exists()):
            row = {"delivered": None, "request": "HAND-AUTHORED SHOWPIECE (not built by the agent): " + d.name}
            cards.append(_card(d, row, out))
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Oresme gallery</title>"
            f'<script type="module">{(Path(__file__).parent / "static" / "model-viewer.min.js").read_text()}</script>'
            f"<style>{CSS}</style><header><h1>Oresme projects</h1><p>Every item was built by tools and checked by the harness; "
            "open the REPORT for exactly what was and was not verified. Drag a model to rotate it; tabs switch to studio renders and motion.</p></header>"
            f'<div class="grid">{"".join(cards)}</div><script>{JS}</script>')
    (out / "index.html").write_text(page)
    return out / "index.html"
