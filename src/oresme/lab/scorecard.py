"""Same-metric scorecards and blunt comparison. Reference and built design are measured by IDENTICAL code."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from oresme.harness.requirements import Requirement
from oresme.harness.validation import Measurement, validate
from oresme.tools.cad import run_cad_script
from oresme.tools.dfm import dfm_measurements

# For metrics with a clear "better" direction among designs that BOTH pass the spec.
BETTER = {"part_count": "lower", "mass_g": "lower", "volume_mm3": "lower", "overhang_area_mm2": "lower", "surface_area_mm2": "lower"}


@dataclass
class Scorecard:
    subject: str                              # "reference:<id>" | "built:<run id>"
    metrics: dict[str, float] = field(default_factory=dict)
    passes: dict[str, bool] = field(default_factory=dict)   # requirement id -> bool
    all_pass: bool = False
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1, sort_keys=True)


def measure_step_file(step: Path, density_g_cm3: float, workdir: Path, features: list | None = None, motion: dict | None = None,
                      fixtures: list | None = None, part_density: dict | None = None, probes: list | None = None) -> list[Measurement]:
    """Measure a professional STEP file with the same kernel code used on our own designs."""
    script = f"from build123d import *\nresult = import_step({str(Path(step).resolve())!r})\n"
    res = run_cad_script(script, workdir, density_g_cm3, motion=motion, fixtures=fixtures, part_density=part_density)
    ms = list(res.measurements)
    try:
        ms += dfm_measurements(res.step_path, features=features)
    except Exception:
        pass
    if probes:
        try:
            from oresme.tools.probes import probe_measurements
            ms += probe_measurements(res.step_path, probes, fixtures)
        except Exception:
            pass       # probe requirements then stay unmeasured (never passed)
    return ms


def scorecard(subject: str, measurements: list[Measurement], reqs: list[Requirement]) -> Scorecard:
    rep = validate(reqs, measurements)
    notes = [f"unmeasured: {f.requirement.id} ({f.requirement.metric})" for f in rep.findings if f.status == "unmeasured"]
    return Scorecard(subject, {m.metric: m.value for m in measurements},
                     {f.requirement.id: f.status == "pass" for f in rep.findings}, rep.all_pass, notes)


def compare(built: Scorecard, ref: Scorecard) -> dict:
    """Blunt, symmetric comparison. No narrative: a verdict per requirement and per directional metric."""
    reqs = sorted(set(built.passes) | set(ref.passes))
    per_req = {r: {"built": built.passes.get(r), "reference": ref.passes.get(r)} for r in reqs}
    metrics = {}
    for k, direction in BETTER.items():
        if k in built.metrics and k in ref.metrics:
            b, r = built.metrics[k], ref.metrics[k]
            winner = "tie" if abs(b - r) <= 1e-9 * max(abs(b), abs(r), 1) else \
                ("built" if (b < r) == (direction == "lower") else "reference")
            metrics[k] = {"built": b, "reference": r, "better": direction, "winner": winner,
                          "built_vs_ref_pct": (b - r) / r * 100 if r else None}
    missing = [n for n in ref.notes if n.startswith("unmeasured") or n.startswith("UNSCORABLE")]
    if missing:   # a missing measurement is a task/scorer defect, never a verdict
        verdict = "INVALID TASK: reference could not be measured on " + "; ".join(missing)
    elif any(n.startswith("UNSCORABLE") for n in built.notes):
        verdict = "built output UNSCORABLE (counts as a failure): " + built.notes[0][:160]
    elif built.all_pass and ref.all_pass:
        verdict = "both meet the spec; compare efficiency metrics"
    elif built.all_pass:
        verdict = "built meets the spec, reference does not"
    elif ref.all_pass:
        verdict = "reference meets the spec, built does not"
    else:
        verdict = "neither meets the spec"
    return {"verdict": verdict, "requirements": per_req, "metrics": metrics}


def measure_mesh_file(path: Path, density_g_cm3: float, features: list | None = None) -> list[Measurement]:
    """Geometry metrics for STL references (no B-rep, so no hole analysis or FEA). Same metric names as the CAD kernel.
    Mesh volume is only meaningful for a watertight mesh; `mesh_watertight` records that and callers must check it."""
    import tempfile

    import numpy as np
    import trimesh

    from oresme.harness.requirements import Evidence
    mesh = trimesh.load_mesh(path)
    src = "trimesh (STL mesh)"
    e = Evidence.CALCULATED
    vol = float(abs(mesh.volume)) if mesh.is_watertight else float("nan")
    ms = [Measurement("volume_mm3", vol, e, src), Measurement("mass_g", vol / 1000 * density_g_cm3, e, src),
          Measurement("bbox_x_mm", float(mesh.extents[0]), e, src), Measurement("bbox_y_mm", float(mesh.extents[1]), e, src),
          Measurement("bbox_z_mm", float(mesh.extents[2]), e, src), Measurement("surface_area_mm2", float(mesh.area), e, src),
          Measurement("mesh_watertight", 1.0 if mesh.is_watertight else 0.0, e, src),
          Measurement("is_valid", 1.0 if mesh.is_watertight else 0.0, e, src + " (watertight => valid solid)"),
          Measurement("solid_count", float(len(mesh.split(only_watertight=False))), e, src)]
    from oresme.tools.dfm import metrics_from_mesh
    ms += metrics_from_mesh(mesh, features=features)
    return ms
