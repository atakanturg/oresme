"""Shared display scene for previews / GLB / animation: per-part mesh + colour + PBR finish from materials.json.
CLI (own process, OCC import can be heavy):  python -m oresme.tools.scene MODEL.step MATERIALS.json|- OUT.glb"""
from __future__ import annotations

import json
import struct
from fnmatch import fnmatch
import sys
from pathlib import Path

PALETTE = ["#4f8fd6", "#e07b39", "#4fb286", "#b574d6", "#e2c044", "#d9566f", "#5bc0cf", "#8c9aa8"]
# (metallic, roughness) by material family; plastics get a satin look, elastomers are matte
FINISH = {"aluminium": (0.92, 0.32), "steel": (0.9, 0.38), "titanium": (0.85, 0.42), "brass": (0.95, 0.28), "copper": (0.95, 0.3),
          "magnesium": (0.8, 0.45), "plastic": (0.0, 0.42), "elastomer": (0.0, 0.85), "composite": (0.15, 0.35),
          "glass": (0.0, 0.08), "wood": (0.0, 0.7)}


def hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def load_scene(step: Path, materials: Path | None = None) -> list[dict]:
    """[{name, material, color(hex), metallic, roughness, verts(Nx3), tris(Mx3)}]. Parts whose material colours collide get
    distinct palette colours (finish kept) so assemblies never render as one grey blob."""
    import numpy as np
    from oresme.calc.materials import get_material
    from oresme.tools.multimat import solid_meshes
    spec = json.loads(Path(materials).read_text()) if materials and Path(materials).exists() else {}
    parts = []
    for i, (name, v, t) in enumerate(solid_meshes(step)):
        try:
            m = get_material(spec.get("parts", {}).get(name) or spec.get("default") or "PLA")
            col, (met, rough), mname = m.color, FINISH.get(m.family, (0.0, 0.5)), m.name
        except Exception:
            col, met, rough, mname = "#9aa0a6", 0.0, 0.5, ""
        for pat, hexcol in (spec.get("colors") or {}).items():          # optional per-part colour override (fnmatch patterns), e.g. two-tone skin/actuator schemes
            if fnmatch(name, pat):
                col = hexcol
        for pat, mr in (spec.get("finish") or {}).items():
            if fnmatch(name, pat):
                met, rough = mr
        parts.append({"name": name, "material": mname, "color": col, "metallic": met, "roughness": rough,
                      "verts": np.array(v, dtype=float).reshape(-1, 3), "tris": np.array(t, dtype=int).reshape(-1, 3)})
    n_names = len({p["name"] for p in parts})
    if spec.get("colors"):                       # explicit scheme: never recolour
        return parts
    if n_names > 1 and len({p["color"] for p in parts}) < min(n_names, 3) or not spec:
        seen = {}
        for p in parts:
            key = p["name"]
            seen.setdefault(key, PALETTE[len(seen) % len(PALETTE)])
            if not spec or p["metallic"] < 0.5:
                p["color"] = seen[key]
    return parts


def write_glb(parts: list[dict], path: Path) -> None:
    import numpy as np
    bin_, views, accs, meshes, nodes, mats = bytearray(), [], [], [], [], []
    for i, p in enumerate(parts):
        v, t = p["verts"].astype("<f4"), p["tris"].astype("<u4")
        f = v[t]                                    # flat normals per triangle -> crisp CAD look
        n = np.cross(f[:, 1] - f[:, 0], f[:, 2] - f[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        pos, nor = f.reshape(-1, 3).astype("<f4"), np.repeat(n, 3, axis=0).astype("<f4")
        idx = np.arange(len(pos), dtype="<u4")
        for arr, tgt, comp, typ in ((pos, 34962, 5126, "VEC3"), (nor, 34962, 5126, "VEC3"), (idx, 34963, 5125, "SCALAR")):
            while len(bin_) % 4:
                bin_.append(0)
            views.append({"buffer": 0, "byteOffset": len(bin_), "byteLength": arr.nbytes, "target": tgt})
            acc = {"bufferView": len(views) - 1, "componentType": comp, "count": len(arr) if typ == "VEC3" else len(idx), "type": typ}
            if arr is pos:
                acc["min"], acc["max"] = pos.min(0).tolist(), pos.max(0).tolist()
            accs.append(acc)
            bin_ += arr.tobytes()
        r, g, b = hex_rgb(p["color"])
        mats.append({"name": p["material"] or p["name"], "pbrMetallicRoughness": {"baseColorFactor": [r, g, b, 1], "metallicFactor": p["metallic"],
                                                                                  "roughnessFactor": p["roughness"]}})
        a = len(accs) - 3
        meshes.append({"name": p["name"], "primitives": [{"attributes": {"POSITION": a, "NORMAL": a + 1}, "indices": a + 2, "material": i}]})
        nodes.append({"name": p["name"], "mesh": i})
    # CAD is Z-up, glTF is Y-up: rotate -90 deg about X on a root node
    root = {"name": "model", "children": list(range(len(nodes))), "rotation": [-0.7071068, 0, 0, 0.7071068]}
    j = {"asset": {"version": "2.0", "generator": "oresme"}, "scene": 0, "scenes": [{"nodes": [len(nodes)]}], "nodes": nodes + [root],
         "meshes": meshes, "materials": mats, "accessors": accs, "bufferViews": views, "buffers": [{"byteLength": len(bin_)}]}
    js = json.dumps(j).encode()
    js += b" " * (-len(js) % 4)
    bin_ += b"\0" * (-len(bin_) % 4)
    Path(path).write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(bin_)) + struct.pack("<II", len(js), 0x4E4F534A) + js
                           + struct.pack("<II", len(bin_), 0x004E4942) + bytes(bin_))


if __name__ == "__main__":
    mj = None if sys.argv[2] == "-" else Path(sys.argv[2])
    write_glb(load_scene(Path(sys.argv[1]), mj), Path(sys.argv[3]))
