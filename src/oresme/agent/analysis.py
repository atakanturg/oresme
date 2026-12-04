"""Single code path for load-case analysis, used by the design agent AND by the lab on professional references."""
from __future__ import annotations

import json
import tempfile
from dataclasses import replace
from pathlib import Path

from oresme.calc.materials import Material
from oresme.harness.requirements import Evidence
from oresme.harness.spec import LoadCase
from oresme.harness.validation import Measurement
from oresme.tools.fea import FeaError, Load, Region, run_static_auto


def lc_regions(lc: LoadCase):
    def reg(d):
        return Region(d["axis"], d.get("side", "min"), float(d.get("value", 0)), float(d.get("tol", 1e-3)),
                      d.get("kind", "plane"), float(d.get("x", 0)), float(d.get("y", 0)), float(d.get("r", 0)))
    return [reg(d) for d in lc.fixed], [Load(reg(d), tuple(float(x) for x in d["force"])) for d in lc.loads]


def _multi(parts, part_mats):
    """(parts, part_mats) if more than one distinct material is in play, else (None, None) so the uniform fast path is used."""
    if parts and part_mats and len({part_mats[p["label"]].name for p in parts}) > 1:
        return parts, part_mats
    return None, None


def _isolated_part_step(step: Path, label: str, parts: list[dict], workdir: Path) -> Path:
    """Export one labelled STEP solid using its unique sidecar COM as the identifier.

    STEP importers do not consistently preserve assembly labels. The CAD worker's
    sidecar is authoritative; COM matching is the same strategy used by the bonded
    mesher. Ambiguous or stale mappings fail closed.
    """
    matches = [p for p in parts if p.get("label") == label]
    if len(matches) != 1 or len(matches[0].get("com", [])) != 3:
        raise FeaError(f"load case selects unknown or ambiguous solid label {label!r}")
    target = [float(x) for x in matches[0]["com"]]
    script = (
        "from build123d import *\n"
        f"shape = import_step({str(Path(step).resolve())!r})\n"
        "solids = list(shape.solids())\n"
        f"target = {target!r}\n"
        "dist = [sum((float(getattr(s.center(CenterOf.MASS), a)) - target[i])**2 "
        "for i, a in enumerate(('X','Y','Z'))) for s in solids]\n"
        "order = sorted(range(len(dist)), key=lambda i: dist[i])\n"
        "if not order or dist[order[0]] > 0.05**2 or (len(order) > 1 and abs(dist[order[1]]-dist[order[0]]) < 1e-10):\n"
        "    raise ValueError('part label cannot be mapped uniquely to one STEP solid by COM')\n"
        "result = solids[order[0]]\n"
        f"result.label = {label!r}\n"
    )
    from oresme.tools.cad import run_cad_script
    try:
        return run_cad_script(script, workdir / "part_export").step_path
    except Exception as e:
        raise FeaError(f"cannot isolate selected load-case solid {label!r}: {e}") from e


def safety_factors(fine, mat: Material, parts=None, part_mats=None, build_dir=None):
    """(isotropic SF, printed worst-case SF, notes). Printed SF additionally limits each element by its material's across-layer strength
    (z_strength x yield): against the interlayer stress for the chosen build direction, or, with no build direction, against the peak von Mises
    (worst case: any orientation). Always <= the isotropic SF."""
    import numpy as np
    ex = fine.extra
    vm = np.maximum(ex["vm_el"], 1e-12)
    lab = ex.get("lab")
    if lab is not None:
        from oresme.tools.fea import element_fields
        y = element_fields(lab, parts, part_mats, lambda m: m.yield_mpa)
        zs = element_fields(lab, parts, part_mats, lambda m: m.z_strength)
    else:
        y, zs = np.full_like(vm, mat.yield_mpa), np.full_like(vm, mat.z_strength)
    sf_iso = float((y / vm).min())
    drive = np.maximum(ex["interlayer_el"], 1e-12) if build_dir is not None and "interlayer_el" in ex else vm
    sf_z = float((y * zs / drive).min())
    notes = []
    if lab is not None:
        per = {p["label"]: float((y / vm)[lab == i].min()) for i, p in enumerate(parts) if (lab == i).any()}
        notes.append("per-part safety factor (isotropic): " + ", ".join(f"{k}={v:.3g} [{part_mats[k].name}]" for k, v in per.items()))
    return sf_iso, min(sf_iso, sf_z), notes


def fea_measurements(step: Path, mat: Material, lc: LoadCase, mesh_size: float = 3.0, build_dir=None, parts=None, part_mats=None):
    """Coarse + fine solve. Returns (measurements keyed 'metric@LC', notes, n_elements).
    parts/part_mats (label -> Material) give each solid its own material (bonded interfaces); build_dir (FDM/SLA build direction in model
    coordinates) enables the layer-aware safety_factor_printed."""
    if lc.part is not None:
        if not parts:
            raise FeaError(f"load case selects part {lc.part!r}, but the STEP has no CAD-worker part-label sidecar")
        selected = [p for p in parts if p.get("label") == lc.part]
        if len(selected) != 1:
            raise FeaError(f"load case selects unknown or ambiguous solid label {lc.part!r}")
        selected_mat = (part_mats or {}).get(lc.part, mat)
        with tempfile.TemporaryDirectory(prefix="oresme-lc-part-") as td:
            isolated = _isolated_part_step(Path(step), lc.part, parts, Path(td))
            out, notes, n = fea_measurements(isolated, selected_mat, replace(lc, part=None), mesh_size,
                                             build_dir=build_dir)
        return out, [f"selected-part load case: isolated solid {lc.part!r}; all other assembly solids excluded. Supports and loads are idealized on that solid.", *notes], n

    fixed, loads = lc_regions(lc)
    parts, part_mats = _multi(parts, part_mats)
    kw = {"parts": parts, "part_mats": part_mats, "build_dir": build_dir}
    coarse, h1 = run_static_auto(step, mat.E_mpa, mat.nu, fixed, loads, float(mesh_size), **kw)
    fine, h2 = run_static_auto(step, mat.E_mpa, mat.nu, fixed, loads, h1 * 0.7, **kw)
    mc = {m.metric: m.value for m in coarse.measurements}
    mf = {m.metric: m for m in fine.measurements}
    src = mf["deflection_mm"].source
    defl, vm = mf["deflection_mm"].value, mf["max_von_mises_mpa"].value
    out = {k: v for k, v in mf.items() if k != "equilibrium_error"}
    out["fea_deflection_change_pct"] = Measurement("fea_deflection_change_pct", abs(defl - mc["deflection_mm"]) / max(abs(defl), 1e-12) * 100,
                                                  Evidence.CALCULATED, "coarse vs fine mesh")
    out["fea_stress_growth_pct"] = Measurement("fea_stress_growth_pct", (vm - mc["max_von_mises_mpa"]) / max(mc["max_von_mises_mpa"], 1e-12) * 100,
                                              Evidence.CALCULATED, "coarse vs fine mesh")
    label = mat.name if parts is None else "+".join(sorted({m.name for m in part_mats.values()}))
    sf_iso, sf_pr, snotes = safety_factors(fine, mat, parts, part_mats, build_dir)
    if parts is None:
        sf_iso = mat.yield_mpa / vm if vm > 0 else float("inf")      # identical to the single-material definition
        sf_pr = min(sf_iso, sf_pr)
    out["safety_factor"] = Measurement("safety_factor", sf_iso, Evidence.SIMULATED, f"{label} yield / peak von Mises, isotropic ({src})")
    how = "interlayer stress for the chosen build direction" if build_dir is not None else "peak von Mises vs across-layer strength, any orientation (worst case)"
    out["safety_factor_printed"] = Measurement("safety_factor_printed", sf_pr, Evidence.SIMULATED,
                                               f"{label}: min(isotropic SF, z_strength x yield / {how}); z knock-down is an ASSUMED typical value")
    notes = ["assumptions: " + "; ".join(fine.assumptions)] + ([mat.note] if mat.note and parts is None else []) + snotes
    if parts is not None:
        notes += [f"{p['label']}: {part_mats[p['label']].name} ({part_mats[p['label']].source})" for p in parts]
    elif mat.anisotropic:
        notes.append(f"{mat.name}: across-layer strength x{mat.z_strength} and stiffness x{mat.z_stiffness} of in-plane (ASSUMED typical); K is isotropic with in-plane E, "
                     f"so deflection along the build axis is under-estimated by up to {1/mat.z_stiffness:.2f}x")
    if out["fea_deflection_change_pct"].value > 5:
        notes.append(f"WARNING: deflection changed {out['fea_deflection_change_pct'].value:.1f}% between meshes; refine before trusting")
    if mf["equilibrium_error"].value > 1e-3:
        notes.append("WARNING: reaction forces do not balance the load; result invalid")
    return {f"{k}@{lc.id}": m for k, m in out.items()}, notes, fine.n_elements


# ---- modal / buckling / thermal (same discipline: spec-owned cases, spec mesh, two mesh levels, honest notes) ----
def _two_levels(run, step, mesh_size):
    from oresme.tools.modal_thermal import _run_auto
    coarse, h1 = _run_auto(run, step, float(mesh_size))
    fine, h2 = _run_auto(run, step, h1 * 0.7)
    return {m.metric: m for m in coarse.measurements}, fine, h2


def _chg(a, b):
    return Measurement("", abs(b - a) / max(abs(b), 1e-12) * 100, Evidence.CALCULATED, "coarse vs fine mesh")


def modal_measurements(step: Path, mat: Material, case, mesh_size: float = 3.0, parts=None, part_mats=None):
    """case: ModalCase. Keys: modal_freq_hz@ID:k, first_mode_hz@ID, modal_change_pct@ID."""
    from oresme.tools.modal_thermal import run_modal
    fixed, _ = lc_regions(LoadCase(case.id, case.fixed, []))
    parts, part_mats = _multi(parts, part_mats)
    mc, fine, _ = _two_levels(lambda s, h: run_modal(s, mat.E_mpa, mat.nu, mat.density_g_cm3, fixed, case.n_modes, h, parts=parts, part_mats=part_mats), step, mesh_size)
    mf = {m.metric: m for m in fine.measurements}
    out = {f"{k}@{case.id}" if ":" not in k else f"{k.split(':')[0]}@{case.id}:{k.split(':')[1]}": m for k, m in mf.items()}
    chg = _chg(mc["first_mode_hz"].value, mf["first_mode_hz"].value)
    out[f"modal_change_pct@{case.id}"] = Measurement("modal_change_pct", chg.value, chg.evidence, chg.source)
    notes = ["assumptions: " + "; ".join(fine.assumptions), "free-vibration frequencies depend on rigid-support idealisation; real joints are softer (frequencies lower)"]
    if chg.value > 3:
        notes.append(f"WARNING: first mode changed {chg.value:.1f}% between meshes; refine before trusting")
    return out, notes, fine.n_elements


def buckling_measurements(step: Path, mat: Material, lc: LoadCase, mesh_size: float = 3.0, parts=None, part_mats=None):
    from oresme.tools.modal_thermal import run_buckling
    if _multi(parts, part_mats)[0] is not None:
        raise FeaError("buckling with per-part materials is not supported; use a single material for the buckling check")
    fixed, loads = lc_regions(lc)
    mc, fine, _ = _two_levels(lambda s, h: run_buckling(s, mat.E_mpa, mat.nu, fixed, loads, h), step, mesh_size)
    mf = fine.measurements[0]
    chg = _chg(mc["buckling_factor"].value, mf.value)
    out = {f"buckling_factor@{lc.id}": mf, f"buckling_change_pct@{lc.id}": Measurement("buckling_change_pct", chg.value, chg.evidence, chg.source)}
    notes = ["assumptions: " + "; ".join(fine.assumptions), "factor multiplies the load case's loads; real columns/plates buckle earlier (imperfections, eccentricity)"]
    if chg.value > 5:
        notes.append(f"WARNING: buckling factor changed {chg.value:.1f}% between meshes; refine before trusting")
    return out, notes, fine.n_elements


def thermal_measurements(step: Path, mat: Material, tc, mesh_size: float = 3.0, parts=None, part_mats=None):
    """tc: ThermalCase. With per-part materials each part gets its own k (tc.conductivity_w_mk overrides ALL parts).
    Also reports max_temp_margin_c@ID = min over parts of (material max service temp - hottest temperature in that part)."""
    from oresme.tools.modal_thermal import run_thermal
    parts, part_mats = _multi(parts, part_mats)
    k = tc.conductivity_w_mk or mat.k_w_mk
    if not k:
        raise FeaError(f"no thermal conductivity known for {mat.name}")
    part_k = {p["label"]: (tc.conductivity_w_mk or part_mats[p["label"]].k_w_mk) for p in parts} if parts else None
    reg = lambda d: lc_regions(LoadCase("", [d], []))[0][0]
    fixed = [(reg(d), float(d["temp_c"])) for d in tc.fixed_temp]
    srcs = [(None if d.get("volume") else reg(d), float(d["power_w"])) for d in tc.heat]
    conv = [(None if d.get("all") else reg(d), float(d["h"]), float(d.get("ambient_c", tc.ambient_c))) for d in tc.convection]
    mc, fine, _ = _two_levels(lambda s, h: run_thermal(s, k, fixed, srcs, conv, h, parts=parts, part_k=part_k), step, mesh_size)
    mf = {m.metric: m for m in fine.measurements}
    chg = _chg(mc["max_temp_c"].value - tc.ambient_c, mf["max_temp_c"].value - tc.ambient_c)
    out = {f"{n}@{tc.id}": mf[n] for n in ("max_temp_c", "thermal_resistance_k_per_w")}
    out[f"thermal_change_pct@{tc.id}"] = Measurement("thermal_change_pct", chg.value, chg.evidence, chg.source)
    ptemp = fine.extra.get("part_max_temp") or {None: mf["max_temp_c"].value}
    tm = {lbl: (part_mats[lbl].tmax_c if lbl else mat.tmax_c) for lbl in ptemp}
    worst = min(ptemp, key=lambda l: tm[l] - ptemp[l])
    out[f"max_temp_margin_c@{tc.id}"] = Measurement("max_temp_margin_c", tm[worst] - ptemp[worst], Evidence.SIMULATED,
                                                    f"max service temp {tm[worst]:g} C (handbook, assumed) - simulated peak {ptemp[worst]:.1f} C" + (f" in part {worst}" if worst else ""))
    kn = f"{k} W/mK ({mat.name}, handbook value)" if not parts else "per part: " + ", ".join(f"{l}={part_k[l]:g} ({part_mats[l].name})" for l in part_k)
    notes = ["assumptions: " + "; ".join(fine.assumptions), f"conductivity {kn}"]
    if chg.value > 5:
        notes.append(f"WARNING: temperature rise changed {chg.value:.1f}% between meshes; refine before trusting")
    return out, notes, fine.n_elements
