"""Sourced material library. Values are TYPICAL HANDBOOK numbers (ASM/MatWeb/vendor datasheet ranges), NOT certified:
real parts vary by grade, process, orientation (3D prints are anisotropic) and temperature. Every field with no
primary source is labelled in `source` as 'typical handbook, assumed'. cost_usd_kg is an ASSUMED retail price. Nothing here
claims food safety, biocompatibility or certification; those are always manual checks."""
from __future__ import annotations

from dataclasses import dataclass, field

HB = "typical handbook, assumed"


@dataclass(frozen=True)
class Material:
    name: str
    density_g_cm3: float
    E_mpa: float          # Young's modulus (printed polymers: in the layer plane)
    nu: float             # Poisson ratio
    yield_mpa: float      # yield (or typical tensile strength for brittle/printed polymers; in-plane)
    note: str = ""
    uts_mpa: float = 0.0
    k_w_mk: float = 0.0           # thermal conductivity
    cte_um_mk: float = 0.0        # linear thermal expansion, 1e-6/K
    tmax_c: float = 0.0           # max continuous service temperature (assumed, conservative; polymers: below Tg / HDT)
    tg_c: float | None = None     # glass transition (polymers)
    cost_usd_kg: float = 0.0      # ASSUMED retail cost per kg
    z_strength: float = 1.0       # across-layer strength knock-down (1 = isotropic); ASSUMED typical for the process
    z_stiffness: float = 1.0      # across-layer stiffness knock-down; ASSUMED typical
    process: str = ""             # "fdm" | "sla" | "sls" | "" (not a print material)
    color: str = "#9aa0a6"        # display colour for STEP/3MF/AMF
    mu: dict = field(default_factory=dict, compare=False)   # dry static friction vs mate family: steel, aluminium, self, plastic (assumed ranges' midpoint)
    source: str = HB
    family: str = ""

    @property
    def anisotropic(self) -> bool:
        return self.z_strength < 1.0 or self.z_stiffness < 1.0


def _m(name, rho, E, nu, ys, uts, k, cte, tmax, cost, color, mu=None, tg=None, zs=1.0, zE=1.0, proc="", src=HB, note="", fam=""):
    return Material(name, rho, E, nu, ys, note, uts, k, cte, tmax, tg, cost, zs, zE, proc, color, mu or {}, src, fam or name.split("-")[0])


_FDM = "FDM print: anisotropic (Z / across layers weaker); "
LIBRARY = [
    # ---- metals ----
    _m("Al6061-T6", 2.70, 68900, .33, 276, 310, 167, 23.6, 150, 4, "#c0c6cc", {"steel": .61, "aluminium": 1.05, "self": 1.05}, src="ASM/MatWeb 6061-T6 typical minimum yield; E 68.9 GPa", note="wrought, typical minimum yield", fam="aluminium"),
    _m("Al7075-T6", 2.81, 71700, .33, 503, 572, 130, 23.4, 120, 7, "#b4bcc4", {"steel": .6, "aluminium": 1.0, "self": 1.0}, src="ASM/MatWeb 7075-T6 typical", note="wrought, high strength, poor weldability", fam="aluminium"),
    _m("Al5052-H32", 2.68, 70300, .33, 193, 228, 138, 23.8, 150, 4.5, "#c8ced4", {"steel": .6, "aluminium": 1.0, "self": 1.0}, src="ASM/MatWeb 5052-H32 typical", note="sheet alloy, good formability", fam="aluminium"),
    _m("Al6063-T5", 2.70, 69500, .33, 145, 186, 201, 23.4, 150, 4, "#c4cad0", {"steel": .61, "aluminium": 1.05, "self": 1.05}, src="ASM/MatWeb 6063-T5 typical (extrusion alloy; min yield ~110 MPa)", note="extrusion alloy for T-slot/V-slot profiles", fam="aluminium"),
    _m("Steel-S235", 7.85, 210000, .30, 235, 360, 50, 12.0, 400, 1.0, "#5d636a", {"steel": .8, "aluminium": .47, "self": .8}, src="EN 10025 S235JR nominal yield (t<=16 mm)", note="structural steel for tube/angle/beam weldments", fam="steel"),
    _m("Steel-1018", 7.87, 205000, .29, 370, 440, 51, 11.5, 400, 1.2, "#5a5f66", {"steel": .8, "aluminium": .47, "self": .8}, src="ASM cold-drawn 1018 typical", note="cold drawn, typical", fam="steel"),
    _m("Steel-4140", 7.85, 205000, .29, 655, 1020, 42.6, 12.3, 400, 2, "#4f545b", {"steel": .8, "aluminium": .47, "self": .8}, src="ASM 4140 normalized typical", note="alloy steel, normalized; heat-treatable to much higher strength", fam="steel"),
    _m("SS304", 8.00, 193000, .29, 215, 505, 16.2, 17.3, 600, 4, "#aeb4ba", {"steel": .7, "aluminium": .5, "self": 1.0}, src="ASM 304 annealed typical", note="annealed, typical", fam="steel"),
    _m("SS316", 8.00, 193000, .27, 205, 515, 16.3, 16.0, 600, 5.5, "#a6acb2", {"steel": .7, "aluminium": .5, "self": 1.0}, src="ASM 316 annealed typical", note="annealed, marine-grade, typical", fam="steel"),
    _m("Ti-6Al-4V", 4.43, 113800, .34, 880, 950, 6.7, 8.6, 350, 40, "#8c9096", {"steel": .36, "aluminium": .5, "self": .5}, src="ASM Ti-6Al-4V annealed typical", note="annealed, typical", fam="titanium"),
    _m("Brass-C360", 8.50, 97000, .34, 310, 385, 115, 20.5, 200, 7, "#c9a24b", {"steel": .35, "aluminium": .4, "self": .5}, src="ASM C36000 half-hard typical", note="free-machining brass", fam="brass"),
    _m("Copper-C110", 8.94, 117000, .34, 69, 220, 388, 17.0, 200, 9, "#b87333", {"steel": .53, "aluminium": .5, "self": 1.0}, src="ASM C11000 annealed typical", note="annealed (soft); cold work raises yield", fam="copper"),
    _m("Mg-AZ31B", 1.77, 45000, .35, 200, 260, 96, 26.0, 100, 5, "#8f989e", {"steel": .4, "aluminium": .4, "self": .5}, src="ASM AZ31B-H24 typical", note="flammable chips when machining; corrodes", fam="magnesium"),
    # ---- FDM / SLS / SLA polymers ----
    _m("PLA", 1.24, 2600, .36, 50, 55, .13, 68, 50, 22, "#e8e2d0", {"steel": .4, "self": .5}, tg=60, zs=.5, zE=.85, proc="fdm", src="PRINTED-part E 2.3-3.4 GPa (Prusament TDS 2.3-2.4; Bambu 2.58; Tymrak 2014 3.37), yield 35-59 MPa (docs/CALIBRATION.md); E lowered from 3500 (neat-resin value) to 2600; Z factors assumed", note=_FDM + "creeps and softens near Tg 60 C", fam="plastic"),
    _m("PETG", 1.27, 1600, .38, 45, 50, .20, 60, 65, 25, "#9fd3e6", {"steel": .35, "self": .5}, tg=80, zs=.5, zE=.85, proc="fdm", src="PRINTED-part Prusament PETG TDS: yield 47-50 MPa, E 1.5-1.6 GPa (E lowered from 2100); Z 0.44 in one P1S study (zs lowered .55->.50); see docs/CALIBRATION.md", note=_FDM + "creeps under sustained load", fam="plastic"),
    _m("ABS", 1.04, 2200, .35, 30, 32, .17, 90, 80, 25, "#d9d9d6", {"steel": .4, "self": .5}, tg=105, zs=.6, zE=.9, proc="fdm", src="PRINTED-part yield: Stratasys ABS-M30 30.8 (XZ)/27.5 (ZX) MPa, Tymrak 2014 28.5; E 2.3-2.4 GPa. Yield lowered from 40 (injection-moulded value) to 30; Z factors assumed", note=_FDM + "warps; enclosure advised; injection-moulded ABS is stronger (~40 MPa), treated conservatively here", fam="plastic"),
    _m("ASA", 1.07, 2000, .35, 30, 34, .17, 95, 85, 30, "#cfcfcc", {"steel": .4, "self": .5}, tg=100, zs=.6, zE=.9, proc="fdm", src="no printed-ASA datasheet found; lowered with ABS (printed ABS yield 28-31 MPa); Z factors assumed", note=_FDM + "UV-stable ABS alternative, warps; enclosure advised", fam="plastic"),
    _m("PC", 1.20, 2200, .37, 60, 65, .21, 68, 110, 45, "#d6e0e6", {"steel": .4, "self": .5}, tg=147, zs=.65, zE=.9, proc="fdm", src="vendor datasheet ranges (PC filament); Z factors assumed", note=_FDM + "needs ~270 C hotend, enclosure; hygroscopic", fam="plastic"),
    _m("PA12", 1.01, 1500, .40, 45, 48, .25, 100, 80, 70, "#e4e4de", {"steel": .35, "self": .4}, tg=45, zs=.6, zE=.9, proc="fdm", src="vendor datasheet ranges; Z factors assumed", note="FDM/SLS nylon: anisotropic, hygroscopic (dry the filament), strong warping on FDM", fam="plastic"),
    _m("PA12-SLS", 1.01, 1700, .40, 48, 48, .25, 100, 80, 60, "#e6e6e0", {"steel": .35, "self": .4}, tg=45, zs=.9, zE=.95, proc="sls", src="EOS PA2200 class datasheet; Z factors assumed", note="SLS nylon: near-isotropic, powder-coated rough surface, hygroscopic", fam="plastic"),
    _m("PA6-CF", 1.20, 6000, .38, 70, 80, .30, 40, 120, 80, "#2b2b2e", {"steel": .3, "self": .4}, tg=50, zs=.35, zE=.5, proc="fdm", src="vendor datasheet XY ranges; Z factors assumed (fibres align in-plane)", note=_FDM + "chopped carbon fibre, very weak across layers, abrasive (hardened nozzle), dry before printing", fam="plastic"),
    _m("TPU", 1.21, 26, .48, 30, 35, .20, 150, 80, 35, "#e86a5c", {"steel": .8, "self": 1.0}, tg=-30, zs=.7, zE=.9, proc="fdm", src="vendor datasheet 95A ranges; Z factors assumed", note="FDM flexible TPU 95A: hyperelastic, linear FEA is only valid for tiny strains", fam="elastomer"),
    _m("PEEK", 1.30, 3600, .38, 90, 100, .25, 47, 250, 400, "#b99a6b", {"steel": .35, "self": .4}, tg=143, zs=.6, zE=.9, proc="fdm", src="vendor datasheet ranges; Z factors assumed", note=_FDM + "needs ~400 C hotend, heated chamber; expensive", fam="plastic"),
    _m("Resin", 1.15, 2400, .38, 50, 55, .20, 80, 50, 60, "#d8c9a0", {"steel": .4, "self": .5}, tg=60, zs=.9, zE=.95, proc="sla", src="vendor datasheet ranges (standard resins); Z factor assumed", note="SLA photopolymer: brittle, near-isotropic after cure, creeps; datasheet values vary by resin", fam="plastic"),
    _m("Resin-Tough", 1.12, 2700, .38, 46, 46, .20, 85, 60, 100, "#b9c2cc", {"steel": .4, "self": .5}, tg=50, zs=.9, zE=.95, proc="sla", src="vendor datasheet ranges (tough/ABS-like resins); Z factor assumed", note="SLA tough resin: less brittle than standard, creeps, UV/water sensitive", fam="plastic"),
    # ---- composites ----
    _m("CFRP-QI", 1.55, 55000, .30, 450, 550, 5, 2.5, 120, 80, "#222428", {"steel": .3, "self": .4}, tg=150, src="quasi-isotropic carbon/epoxy laminate effective values, typical handbook, assumed; layup-specific in reality", note="EFFECTIVE in-plane values only; through-thickness and interlaminar strength are far lower, not modelled", fam="composite"),
    _m("G10-FR4", 1.85, 18600, .14, 280, 310, .29, 12, 130, 20, "#c2cc7a", {"steel": .3, "self": .4}, tg=130, src="NEMA G-10/FR-4 laminate datasheet typical (lengthwise)", note="glass-epoxy laminate; weaker across layers and crosswise", fam="composite"),
    # ---- elastomers (linear FEA invalid beyond tiny strain) ----
    _m("Silicone", 1.15, 2.0, .49, 7, 8, .20, 250, 200, 15, "#e9e4dc", {"steel": 1.0, "self": 2.0}, src="Shore 40A silicone rubber typical, assumed", note="hyperelastic: small-strain E only; linear FEA unreliable", fam="elastomer"),
    _m("EPDM", 1.00, 5.0, .49, 10, 12, .25, 160, 120, 5, "#1d1d1f", {"steel": .8, "self": 1.5}, src="EPDM 60A rubber typical, assumed", note="hyperelastic: small-strain E only; linear FEA unreliable", fam="elastomer"),
    # ---- glass, wood ----
    _m("Glass-SodaLime", 2.50, 70000, .22, 40, 40, 1.0, 9, 400, 2, "#bfe3e8", {"steel": .5, "self": .9}, src="soda-lime glass handbook; 'yield' = design tensile strength (brittle, scatter large)", note="brittle: fails suddenly; strength governed by surface flaws", fam="glass"),
    _m("Plywood-Birch", 0.68, 9000, .30, 30, 50, .13, 5, 100, 1.5, "#d9b77e", {"steel": .4, "self": .4}, src="birch plywood typical along face grain; design strength assumed", note="orthotropic, moisture-sensitive; E/strength along face grain", fam="wood"),
    _m("Pine", 0.50, 9000, .35, 30, 40, .12, 5, 100, 1.2, "#e0c08a", {"steel": .4, "self": .4}, src="softwood along grain, typical handbook, assumed", note="orthotropic, strongly grain-dependent; across-grain much weaker", fam="wood"),
]
MATERIALS = {m.name: m for m in LIBRARY}
ALIASES = {"TPU95A": "TPU", "TPU-95A": "TPU", "Al6061": "Al6061-T6", "6061": "Al6061-T6", "7075": "Al7075-T6", "5052": "Al5052-H32",
           "1018": "Steel-1018", "4140": "Steel-4140", "304": "SS304", "316": "SS316", "Ti64": "Ti-6Al-4V", "C360": "Brass-C360",
           "C110": "Copper-C110", "AZ31": "Mg-AZ31B", "Nylon": "PA12", "PA6CF": "PA6-CF", "FR4": "G10-FR4", "G10": "G10-FR4", "CFRP": "CFRP-QI",
           "Glass": "Glass-SodaLime", "Plywood": "Plywood-Birch"}


def get_material(name: str) -> Material:
    name = ALIASES.get(name, name)
    try:
        return MATERIALS[name]
    except KeyError:
        raise KeyError(f"unknown material {name!r}; known: {sorted(MATERIALS)}") from None


def friction(a: str, b: str) -> tuple[float, str]:
    """Dry static friction coefficient between two library materials (ASSUMED handbook midpoints; real values vary 2x with finish/lubrication)."""
    ma, mb = get_material(a), get_material(b)
    key = lambda x, y: "self" if x.name == y.name else y.family if y.family in x.mu else "steel" if "steel" in x.mu and y.family == "steel" else ""
    for x, y in ((ma, mb), (mb, ma)):
        k = key(x, y)
        if k and k in x.mu:
            return x.mu[k], f"{x.name} vs {k}: typical handbook midpoint, dry, assumed"
    return float("nan"), "no friction data for this pair"


def process_of(name: str) -> str:
    return get_material(name).process
