"""(1) FDM material DB vs published printed-part data. Each entry: DB value vs literature [lo, hi] with URL. Verdict: inside -> OK;
above hi -> OPTIMISTIC (strength/stiffness); below lo -> CONSERVATIVE. Z knock-down: lower DB factor is the safe side."""
from _common import row
from oresme.calc.materials import get_material

PR_PLA = "Prusament PLA TDS (reseller copy) https://www.matterhackers.com/r/xFvGl8"
PR_PETG = "Prusament PETG TDS (reseller copy) https://www.3dprintergear.com.au/assets/files/technical-data-sheet%20(1).pdf"
STR_ABS = "Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf"
STR_PA = "Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf"
TYM = "Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49"
BAMBU = "Bambu PLA Basic TDS via retailers https://filament2print.com/en/bio-sustainable/3506-pla-basic-bambu-lab.html"
THESIS = "Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671"

# (material, property attr, lo, hi, unit, source)
RANGES = [
    ("PLA", "E_mpa", 2300, 3368, "MPa", f"{PR_PLA} (2.3-2.4 GPa printed); {BAMBU} (2.58); {TYM} (3.37)"),
    ("PLA", "yield_mpa", 35, 59, "MPa", f"{BAMBU} (35+-4); {PR_PLA} (51-59); {TYM} (56.6)"),
    ("PETG", "E_mpa", 1500, 1600, "MPa", f"{PR_PETG} printed 1.5-1.6 GPa (another PETG sheet quotes 2.98 GPa: unreconciled)"),
    ("PETG", "yield_mpa", 47, 50, "MPa", PR_PETG),
    ("ABS", "E_mpa", 1807, 2400, "MPa", f"{STR_ABS} (2.3-2.4); {TYM} (1.81)"),
    ("ABS", "yield_mpa", 27.5, 30.8, "MPa", f"{STR_ABS}; {TYM} (28.5 UTS)"),
    ("PA12", "E_mpa", 1250, 1510, "MPa", STR_PA),
    ("PA12", "yield_mpa", 41.8, 49.3, "MPa", STR_PA),
]
# Z / in-plane strength ratio literature (lo, hi)
Z = [("PLA", 0.80, 0.80, f"{THESIS} (derived 1/1.246); one Prusament sheet shows vertical >= horizontal, i.e. NOT a Z-tension test"),
     ("PETG", 0.44, 0.44, f"{THESIS} (derived 1/2.279)"),
     ("ABS", 0.70, 0.89, f"{THESIS} (0.70); {STR_ABS} ZX/XZ yield 27.5/30.8 = 0.89 (industrial heated chamber; ZX elongation only 1.8%)"),
     ("PA12", 0.85, 0.85, f"{STR_PA} ZX/XZ yield 41.8/49.3 (industrial machine)")]


def rows():
    out = []
    for name, attr, lo, hi, unit, src in RANGES:
        v = getattr(get_material(name), attr)
        mid = (lo + hi) / 2
        if v > hi * 1.05:
            verdict = "OPTIMISTIC"
        elif v < lo * 0.95:
            verdict = "CONSERVATIVE"
        else:
            verdict = "OK"
        pos = "above range" if v > hi else "below range" if v < lo else "inside range"
        out.append(dict(area="FDM", item=f"{name} {attr} (DB vs printed literature {lo:g}-{hi:g})", tool=v, ref=mid, unit=unit, err_pct=(v - mid) / mid * 100, verdict=verdict, source=src, note=pos))
    for name, lo, hi, src in Z:
        v = get_material(name).z_strength
        verdict = "OPTIMISTIC" if v > hi * 1.05 else "OK"
        out.append(dict(area="FDM", item=f"{name} Z-strength knock-down (DB vs {lo:g}-{hi:g})", tool=v, ref=(lo + hi) / 2, unit="ratio", err_pct=(v - (lo + hi) / 2) / ((lo + hi) / 2) * 100, verdict=verdict, source=src,
                        note="lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent"))
    # not-modelled effects: reported explicitly so they are never silently counted as passes
    for item, why in [("infill / wall-count effect on stiffness and strength", "FEA models a SOLID part (print3d.estimate_print uses infill only for mass/time); a 15% gyroid part is far weaker/softer than solid FEA. No calibration possible: not modelled"),
                      ("creep / stress relaxation of PLA, PETG under sustained load", "no creep modulus in DB; I found studies (e.g. https://www.scielo.br/j/rmat/a/k7YbRX5pcCNTvLYVJyPnMFt/abstract/?lang=en) but no usable number, so UNVERIFIED"),
                      ("moisture (nylon) and temperature (PLA near 50 C) knock-down", "not modelled; tmax_c is a single cut-off")]:
        out.append(dict(area="FDM", item=item, tool=float("nan"), ref=float("nan"), unit="", err_pct=float("nan"), verdict="UNVERIFIED", source=why, note=""))
    return out


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['item']:70s} tool={x['tool']:.5g} ref={x['ref']:.5g} {x['note'][:30]}")
