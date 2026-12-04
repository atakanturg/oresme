"""Multi-material export: one 3MF object / AMF volume per labelled solid, named, coloured and tagged with its material, so slicers
(PrusaSlicer, Bambu, Orca, Cura) can assign filaments per part and FreeCAD/Fusion/MeshLab show names and colours.
Run as `python -m oresme.tools.multimat STEP MATERIALS_JSON OUT_DIR` (subprocess, like the other CAD exporters).
materials.json: {"default": "PLA", "parts": {"label": "PETG"}}. Best effort: verify the result opens in your slicer."""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

from oresme.calc.materials import get_material


def solid_meshes(step: Path) -> list[tuple[str, list, list]]:
    """[(label, vertices, triangles)] per solid; labels from the sidecar parts.json (matched by centre of mass) else child labels else s<i>."""
    from build123d import CenterOf, import_step
    shape = import_step(str(step))
    sol = list(shape.solids())
    kids = list(getattr(shape, "children", []) or [])
    names = [(k.label or f"s{i}") for i, k in enumerate(kids)] if len(kids) == len(sol) else [f"s{i}" for i in range(len(sol))]
    pj = Path(step).with_name("parts.json")
    if pj.exists():
        parts = json.loads(pj.read_text())
        used: set[str] = set()      # coincident centres of mass (stator vs magnet ring) are told apart by volume; each label is used once
        for i, s in enumerate(sol):
            c = s.center(CenterOf.MASS)
            vol = getattr(s, "volume", 0.0)
            key = lambda p: (round((p["com"][0] - c.X) ** 2 + (p["com"][1] - c.Y) ** 2 + (p["com"][2] - c.Z) ** 2, 2), abs(p.get("volume_mm3", vol) - vol))
            cand = [p for p in parts if p["label"] not in used] or parts
            names[i] = min(cand, key=key)["label"]
            used.add(names[i])
    out = []
    for n, s in zip(names, sol):
        v, t = s.tessellate(0.05, 0.2)
        out.append((n, [(p.X, p.Y, p.Z) for p in v], [tuple(x) for x in t]))
    return out


def _mat(spec: dict, label: str):
    return get_material(spec.get("parts", {}).get(label) or spec.get("default", "PLA"))


def write_3mf(meshes, spec: dict, path: Path) -> None:
    mats = sorted({_mat(spec, n).name for n, *_ in meshes})
    rgb = lambda m: get_material(m).color.lstrip("#").upper() + "FF"
    res = [f'<basematerials id="1">' + "".join(f'<base name={quoteattr(m)} displaycolor="#{rgb(m)}"/>' for m in mats) + "</basematerials>"]
    build, cfg = [], []
    for i, (n, v, t) in enumerate(meshes):
        oid, m = i + 2, _mat(spec, n)
        res.append(f'<object id="{oid}" type="model" name={quoteattr(n)} pid="1" pindex="{mats.index(m.name)}"><mesh><vertices>'
                   + "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in v) + "</vertices><triangles>"
                   + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in t) + "</triangles></mesh></object>")
        build.append(f'<item objectid="{oid}"/>')
        cfg.append(f'<object id="{oid}" instances_count="1"><metadata type="object" key="name" value={quoteattr(n)}/>'
                   f'<metadata type="object" key="extruder" value="{mats.index(m.name) + 1}"/>'
                   f'<volume firstid="0" lastid="{len(t) - 1}"><metadata type="volume" key="name" value={quoteattr(n + " [" + m.name + "]")}/>'
                   f'<metadata type="volume" key="extruder" value="{mats.index(m.name) + 1}"/></volume></object>')
    model = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<metadata name="Application">Oresme</metadata><resources>' + "".join(res) + "</resources><build>" + "".join(build) + "</build></model>")
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
          '<Default Extension="config" ContentType="text/xml"/></Types>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/Slic3r_PE_model.config", '<?xml version="1.0" encoding="UTF-8"?><config>' + "".join(cfg) + "</config>")


def write_amf(meshes, spec: dict, path: Path) -> None:
    mats = sorted({_mat(spec, n).name for n, *_ in meshes})
    x = ['<?xml version="1.0" encoding="UTF-8"?><amf unit="millimeter"><metadata type="name">Oresme multi-material</metadata>']
    for i, m in enumerate(mats):
        h = get_material(m).color.lstrip("#")
        r, g, b = (int(h[j:j + 2], 16) / 255 for j in (0, 2, 4))
        x.append(f'<material id="{i + 1}"><metadata type="name">{m}</metadata><color><r>{r:.3f}</r><g>{g:.3f}</g><b>{b:.3f}</b><a>1</a></color></material>')
    x.append('<object id="0"><mesh><vertices>')
    off, vols = 0, []
    for n, v, t in meshes:
        x.append("".join(f"<vertex><coordinates><x>{a:.5f}</x><y>{b:.5f}</y><z>{c:.5f}</z></coordinates></vertex>" for a, b, c in v))
        vols.append((n, t, off)); off += len(v)
    x.append("</vertices>")
    for n, t, o in vols:
        m = _mat(spec, n)
        x.append(f'<volume materialid="{mats.index(m.name) + 1}"><metadata type="name">{n}</metadata>'
                 + "".join(f"<triangle><v1>{a + o}</v1><v2>{b + o}</v2><v3>{c + o}</v3></triangle>" for a, b, c in t) + "</volume>")
    x.append("</mesh></object></amf>")
    Path(path).write_text("".join(x))


def export_multimaterial(step: Path, spec: dict, out_dir: Path, base: str = "model_multimaterial") -> dict:
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    meshes = solid_meshes(Path(step))
    write_3mf(meshes, spec, out_dir / f"{base}.3mf")
    write_amf(meshes, spec, out_dir / f"{base}.amf")
    return {f"{base}.3mf": f"{base}.3mf", f"{base}.amf": f"{base}.amf"}


if __name__ == "__main__":
    step, mj, od = sys.argv[1:4]
    print(json.dumps(export_multimaterial(Path(step), json.loads(Path(mj).read_text()), Path(od))))
