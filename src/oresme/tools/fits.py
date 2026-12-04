"""ISO 286-1/-2 limits and fits calculator (hole basis H, common shaft letters) + assumed 3D-print fit guidance.
Table values are the published ISO 286-1/-2 rounded values (um) for nominal sizes 1-500 mm; sizes on a range boundary
belong to the lower range ('over a, up to and including b'). Pure python, deterministic."""
from __future__ import annotations

import re
from dataclasses import dataclass

# size ranges (over, up to and incl.) mm: ISO 286-1 table 1
_RANGES = [(1, 3), (3, 6), (6, 10), (10, 18), (18, 30), (30, 50), (50, 80), (80, 120), (120, 180), (180, 250),
           (250, 315), (315, 400), (400, 500)]
# standard tolerance grades IT5-IT12 in um, one value per range above (ISO 286-1 table 1)
_IT = {
    5: [4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27],
    6: [6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40],
    7: [10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63],
    8: [14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97],
    9: [25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155],
    10: [40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250],
    11: [60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400],
    12: [100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630],
}
# fundamental deviations of shafts in um (ISO 286-2 table 1): es (upper) for d..h, ei (lower) for k..s
_FD = {
    "e": [-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125, -135],
    "f": [-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68],
    "g": [-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20],
    "h": [0] * 13,
    "k": [0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5],      # IT5-IT7 only; 0 for coarser grades
    "m": [2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23],
    "n": [4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40],
    "p": [6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68],
}
# s needs finer ranges (upper bound mm, ei um): ISO 286-2
_S = [(3, 14), (6, 19), (10, 23), (14, 28), (18, 28), (24, 35), (30, 35), (40, 43), (50, 43), (65, 53), (80, 59), (100, 71),
      (120, 79), (140, 92), (160, 100), (180, 108), (200, 122), (225, 130), (250, 140), (280, 158), (315, 170), (355, 190),
      (400, 208), (450, 232), (500, 252)]
SHAFT_LETTERS = sorted(list(_FD) + ["s"])
SOURCE = "ISO 286-1:2010 / 286-2:2010 tables (rounded values)"


@dataclass(frozen=True)
class Fit:
    nominal: float
    code: str
    hole_es_um: float
    hole_ei_um: float
    shaft_es_um: float
    shaft_ei_um: float
    min_clearance_mm: float    # negative = interference
    max_clearance_mm: float
    kind: str                  # clearance | transition | interference

    def render(self) -> str:
        return (f"{self.nominal:g} {self.code}: hole {self.hole_es_um:+.0f}/{self.hole_ei_um:+.0f} um, shaft {self.shaft_es_um:+.0f}/"
                f"{self.shaft_ei_um:+.0f} um -> {self.kind}; min clearance {self.min_clearance_mm:+.4f} mm, max {self.max_clearance_mm:+.4f} mm "
                f"(negative = interference) [{SOURCE}]")


def _range_index(d: float) -> int:
    for i, (a, b) in enumerate(_RANGES):
        if a < d <= b or (i == 0 and d == a):
            return i
    raise ValueError(f"nominal {d} mm outside 1-500 mm")


def it_um(d: float, grade: int) -> float:
    if grade not in _IT:
        raise ValueError(f"IT{grade} unsupported; have {sorted(_IT)}")
    return float(_IT[grade][_range_index(d)])


def shaft_limits_um(d: float, letter: str, grade: int) -> tuple[float, float]:
    """(es, ei) in um."""
    i, it = _range_index(d), it_um(d, grade)
    if letter == "s":
        fd = next(v for ub, v in _S if d <= ub)
    elif letter in _FD:
        fd = _FD[letter][i]
        if letter == "k" and grade > 7:
            fd = 0
    else:
        raise ValueError(f"shaft letter {letter!r} unsupported; have {SHAFT_LETTERS}")
    return (fd, fd - it) if letter in ("e", "f", "g", "h") else (fd + it, float(fd))


def hole_limits_um(d: float, letter: str, grade: int) -> tuple[float, float]:
    """(ES, EI) in um; only H (EI = 0) is tabulated."""
    if letter != "H":
        raise ValueError("only hole position H is supported")
    return it_um(d, grade), 0.0


def parse_fit(code: str) -> tuple[str, int, str, int]:
    m = re.fullmatch(r"\s*([H])(\d{1,2})\s*/\s*([a-z])(\d{1,2})\s*", code)
    if not m:
        raise ValueError(f"fit {code!r} must look like H7/g6 (hole basis)")
    return m.group(1), int(m.group(2)), m.group(3), int(m.group(4))


def fit(nominal: float, code: str) -> Fit:
    d = float(nominal)
    hl, hg, sl, sg = parse_fit(code)
    ES, EI = hole_limits_um(d, hl, hg)
    es, ei = shaft_limits_um(d, sl, sg)
    mn, mx = (EI - es) / 1000, (ES - ei) / 1000
    kind = "clearance" if mn >= 0 else "interference" if mx <= 0 else "transition"
    return Fit(d, f"{hl}{hg}/{sl}{sg}", ES, EI, es, ei, round(mn, 6), round(mx, 6), kind)


# ---- 3D-print fit guidance (ASSUMED typical values; calibrate with a test coupon on your printer) ----
# diametral clearance (hole minus shaft), mm, for 0.4 mm nozzle, 0.2 mm layers, PLA. Sources: MIT CBA / vendor guides
# (knowledge/mechanical.md #3, #4): moving joints 0.2-0.3 mm per side lore; values here are typical, not standards.
_PRINT_BASE = {"press": 0.0, "snug": 0.1, "slip": 0.25, "loose": 0.4, "print_in_place": 0.5}   # diametral
_MAT_ADD = {"PLA": 0.0, "PETG": 0.05, "ABS": 0.1, "ASA": 0.1, "PA12": 0.1, "TPU": 0.1}
_NOZZLE_SCALE = {0.25: 0.75, 0.4: 1.0, 0.6: 1.25, 0.8: 1.5}


def print_fit(kind: str, material: str = "PLA", nozzle: float = 0.4, process: str = "fdm") -> dict:
    """Diametral clearance to design in (hole diameter = shaft diameter + value). Labelled assumed, never a ledger value."""
    if kind not in _PRINT_BASE:
        raise ValueError(f"kind must be one of {sorted(_PRINT_BASE)}")
    if process == "resin":
        v = {"press": 0.0, "snug": 0.05, "slip": 0.15, "loose": 0.25, "print_in_place": 0.3}[kind]
    else:
        if nozzle not in _NOZZLE_SCALE:
            raise ValueError(f"nozzle must be one of {sorted(_NOZZLE_SCALE)}")
        v = (_PRINT_BASE[kind] + (_MAT_ADD.get(material, 0.05) if kind != "press" else 0)) * _NOZZLE_SCALE[nozzle]
    return {"kind": kind, "process": process, "material": material, "nozzle_mm": nozzle,
            "diametral_clearance_mm": round(v, 3), "per_side_mm": round(v / 2, 3), "evidence": "assumed",
            "note": "typical community/vendor values, not a standard; print a calibration coupon before relying on it"}
