"""compare_materials: run the SAME checks per candidate material on the built geometry and tabulate measured results.
Only solver / geometry outputs appear as numbers; cost and max service temperature come from the library and are labelled assumed."""
from __future__ import annotations

import math
from pathlib import Path

from oresme.calc.materials import get_material
from oresme.tools import print3d
from oresme.tools.fea import FeaError, load_parts

from .analysis import fea_measurements, thermal_measurements


def _volume_mm3(step: Path) -> float | None:
    parts = load_parts(step)
    return sum(p["volume_mm3"] for p in parts) if parts else None


def compare_materials(step: Path, candidates: list[str], lc, tc, mesh_size: float, mesh_fn=None, load_axes=None, allow_supports=True) -> list[dict]:
    """One row per candidate (the candidate replaces every part's material). Keys: material, mass_g, stiffness_n_per_mm, deflection_mm,
    safety_factor, safety_factor_printed, peak_temp_c, temp_margin_c, tmax_c, cost_usd (assumed), print_ok, warp_risk (assumed), notes."""
    vol = _volume_mm3(step)
    F = math.sqrt(sum(sum(f * f for f in L["force"]) for L in lc.loads)) if lc is not None else None
    rows = []
    for name in candidates:
        r = {"material": name, "notes": []}
        try:
            m = get_material(name)
        except KeyError as e:
            r["notes"].append(str(e)); rows.append(r); continue
        r["material"] = m.name
        r["mass_g"] = vol / 1000 * m.density_g_cm3 if vol else float("nan")
        r["cost_usd"] = r["mass_g"] / 1000 * m.cost_usd_kg                     # ASSUMED price
        r["tmax_c"] = m.tmax_c
        bd = None
        if m.process in ("fdm", "sla") and mesh_fn is not None:
            try:
                ms, det = print3d.print_measurements(mesh_fn(), m.name, m.density_g_cm3, load_axes=load_axes, allow_supports=allow_supports)
                d = {x.metric: x.value for x in ms}
                r["print_ok"], r["warp_risk"] = d.get("printable_orientation_ok"), d.get("warp_risk")
                bd = tuple(det["orientation"]["dir"])
            except Exception as e:
                r["notes"].append(f"print check failed: {e}")
        if lc is not None:
            try:
                ms, notes, _ = fea_measurements(step, m, lc, mesh_size, build_dir=bd)
                g = {k.split("@")[0]: v.value for k, v in ms.items()}
                r["deflection_mm"], r["safety_factor"], r["safety_factor_printed"] = g["deflection_mm"], g["safety_factor"], g["safety_factor_printed"]
                r["stiffness_n_per_mm"] = F / g["deflection_mm"] if g["deflection_mm"] > 0 else float("inf")
                r["notes"] += [n for n in notes if n.startswith("WARNING")]
            except FeaError as e:
                r["notes"].append(f"FEA error: {e}")
        if tc is not None:
            try:
                ms, notes, _ = thermal_measurements(step, m, tc, mesh_size)
                r["peak_temp_c"], r["temp_margin_c"] = ms[f"max_temp_c@{tc.id}"].value, ms[f"max_temp_margin_c@{tc.id}"].value
            except FeaError as e:
                r["notes"].append(f"thermal error: {e}")
        if m.family == "elastomer":
            r["notes"].append("hyperelastic: linear FEA indicative only")
        rows.append(r)
    return rows


COLS = [("material", "material", "{}"), ("mass_g", "mass g", "{:.1f}"), ("stiffness_n_per_mm", "stiffness N/mm", "{:.4g}"),
        ("deflection_mm", "defl mm", "{:.3g}"), ("safety_factor", "SF iso", "{:.3g}"), ("safety_factor_printed", "SF printed", "{:.3g}"),
        ("peak_temp_c", "peak C", "{:.1f}"), ("temp_margin_c", "T margin C", "{:.1f}"), ("tmax_c", "tmax C (assumed)", "{:g}"),
        ("cost_usd", "cost $ (assumed)", "{:.2f}"), ("print_ok", "print ok", "{:g}"), ("warp_risk", "warp (assumed)", "{:.2f}")]


def render(rows: list[dict]) -> str:
    used = [c for c in COLS if c[0] == "material" or any(c[0] in r for r in rows)]
    out = ["| " + " | ".join(h for _, h, _ in used) + " |", "|" + "--|" * len(used)]
    for r in rows:
        out.append("| " + " | ".join(f.format(r[k]) if k in r and r[k] is not None else "-" for k, _, f in used) + " |")
    out.append("measured: mass (geometry x library density), deflection/SF/stiffness (FEA, simulated), peak temp (thermal, simulated), print ok (mesh analysis). "
               "ASSUMED library values: tmax, cost, warp risk, z-strength knock-down. 'SF printed' = layer-aware worst case.")
    for r in rows:
        out += [f"- {r['material']}: {n}" for n in r["notes"]]
    return "\n".join(out)
