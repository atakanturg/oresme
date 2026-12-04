#!/usr/bin/env python3
"""Printability of every printed solid of the organic humanoid: best support-minimising orientation (print3d.orientation_search), oriented extents vs
a 220 x 220 x 250 mm bed, support-needed fraction.  Writes print_plan.json / print_plan.md.  Parts are PETG, 0.2 mm layers (analysis only, not sliced)."""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "src"))
import trimesh  # noqa: E402
from oresme.tools import print3d as P3  # noqa: E402
from oresme.tools.multimat import solid_meshes  # noqa: E402

BED = (220.0, 220.0, 250.0)
rows = []
for name, v, t in solid_meshes(HERE / "export/humanoid_unified.step"):
    if name.startswith("act_") or name in ("battery", "controller", "head_electronics"):
        continue
    m = trimesh.Trimesh(np.array(v), np.array(t), process=True)
    s = P3.orientation_search(m)
    b = s["best"]
    om = P3.oriented(m, b["dir"])
    fits = False
    for cand in s["ranked"]:               # best-scoring orientation that also fits the bed
        omc = P3.oriented(m, cand["dir"])
        if omc.extents[0] <= BED[0] and omc.extents[1] <= BED[1] and omc.extents[2] <= BED[2]:
            b, om, fits = cand, omc, True
            break
    rows.append(dict(part=name, volume_cm3=round(float(m.volume) / 1000, 1), orientation=b["label"], extents_mm=[round(float(x)) for x in om.extents], fits_bed=fits,
                     support_fraction=round(float(b.get("support_fraction", 0.0)), 3), bed_contact_mm2=round(float(b.get("bed_contact_mm2", 0.0))),
                     longest_bridge_mm=round(float(b.get("longest_bridge_mm", 0.0)), 1), watertight=bool(m.is_watertight)))
(HERE / "print_plan.json").write_text(json.dumps(rows, indent=1))
md = ["| part | cm3 | orientation | extents mm | fits 220x220x250 | support frac | bridge mm |", "|---|---|---|---|---|---|---|"]
md += [f"| {r['part']} | {r['volume_cm3']} | {r['orientation']} | {'x'.join(map(str, r['extents_mm']))} | {r['fits_bed']} | {r['support_fraction']} | {r['longest_bridge_mm']} |" for r in rows]
(HERE / "print_plan.md").write_text("\n".join(md) + "\n")
print("\n".join(md))
print("all fit:", all(r["fits_bed"] for r in rows), "mean support fraction", round(float(np.mean([r["support_fraction"] for r in rows])), 3))
