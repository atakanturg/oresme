"""Derive task variants without touching the original. Every variant records its parent and transform.

ladder: tighten the mass requirement to a fraction of the reference's (capability frontier).
twin:   perturb the envelope/load by fixed factors so a memorised design cannot match; reference comparison is
        disabled (its geometry no longer fits), so a twin measures builder capability/memorisation only.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .contamination import sha256_file
from .pipeline import LAB


def _write(lab: Path, task: dict, parent: Path) -> Path:
    d = lab / "tasks" / task["id"]
    d.mkdir(parents=True, exist_ok=True)
    task["derived_from"] = {"task": parent.parent.name, "sha256": sha256_file(parent)}
    (d / "task.json").write_text(json.dumps(task, indent=1))
    for f in parent.parent.iterdir():      # fixture files (e.g. a board STEP) travel with the task
        if f.is_file() and f.name != "task.json":
            (d / f.name).write_bytes(f.read_bytes())
    return d / "task.json"


def ladder(task_id: str, fraction: float, lab: Path = LAB) -> str:
    src = lab / "tasks" / task_id / "task.json"
    t = copy.deepcopy(json.loads(src.read_text()))
    new_id = f"{task_id}-m{round(fraction * 100)}"
    t["id"], t["version"] = new_id, t.get("version", 1)
    for r in t["spec"]["requirements"]:
        if r["metric"] == "mass_g":
            ref_mass = t["derivation"]["reference_metrics"]["mass_g"]
            r["target"] = round(ref_mass * fraction, 3)
            r["text"] = f"mass at most {fraction:.0%} of the professional design's"
    t["transform"] = {"kind": "ladder", "mass_fraction": fraction}
    _write(lab, t, src)
    return new_id


def twin(task_id: str, scale_xyz=(1.07, 0.93, 1.1), force_scale=1.25, lab: Path = LAB) -> str:
    src = lab / "tasks" / task_id / "task.json"
    t = copy.deepcopy(json.loads(src.read_text()))
    new_id = f"{task_id}-twin"
    t["id"] = new_id
    ax = {"bbox_x_mm": 0, "bbox_y_mm": 1, "bbox_z_mm": 2}
    dims = {}
    for r in t["spec"]["requirements"]:
        if r["metric"] in ax:
            r["target"] = round(r["target"] * scale_xyz[ax[r["metric"]]], 3)
            dims[r["metric"]] = r["target"]
    for lc in t["spec"]["load_cases"]:
        for ld in lc["loads"]:
            ld["force"] = [round(f * force_scale, 3) for f in ld["force"]]
    # mass/deflection targets scale with volume/load; they are re-derived against the ORIGINAL reference's values
    vol = scale_xyz[0] * scale_xyz[1] * scale_xyz[2]
    for r in t["spec"]["requirements"]:
        if r["metric"] == "mass_g":
            r["target"] = round(r["target"] * vol, 3)
        if r["metric"].startswith("deflection_mm"):
            r["target"] = round(r["target"] * force_scale * 2.0, 3)   # generous: twin tests capability, not tightness
    import re
    t["spec"]["objective"] = re.sub(r"about [0-9.]+ x [0-9.]+ x [0-9.]+ mm",
                                    f"about {dims['bbox_x_mm']:.1f} x {dims['bbox_y_mm']:.1f} x {dims['bbox_z_mm']:.1f} mm",
                                    t["spec"]["objective"]).replace("20 N", f"{20 * force_scale:g} N")
    t["reference"] = None   # no reference comparison for twins
    t["transform"] = {"kind": "twin", "scale_xyz": scale_xyz, "force_scale": force_scale}
    _write(lab, t, src)
    return new_id


def tighten(task_id: str, suffix: str, targets: dict[str, float], lab: Path = LAB) -> str:
    """Tighten selected requirement targets (e.g. beyond the professional design's own worst case). The original stays untouched."""
    src = lab / "tasks" / task_id / "task.json"
    t = copy.deepcopy(json.loads(src.read_text()))
    t["id"] = f"{task_id}-{suffix}"
    for r in t["spec"]["requirements"]:
        if r["id"] in targets:
            r["target"] = targets[r["id"]]
            r["text"] += f" (tightened to {targets[r['id']]})"
    t["transform"] = {"kind": "tighten", "targets": targets}
    _write(lab, t, src)
    return t["id"]
