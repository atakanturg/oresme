"""Curated standard-part tables + `lookup` API + build123d generators (simplified, unthreaded hardware solids).
Dimensions are nominal catalogue values; rows marked 'assumed' are typical vendor numbers, not standards."""
from __future__ import annotations

import math

# ISO 4762 socket head cap screw (head dia dk max, head height k, hex key s, pitch P coarse) and ISO 273 clearance holes
# (fine/medium/coarse) and ISO 262/ISO 724 tapping drill for coarse thread (~75 % engagement). mm.
# name: (dk, k, s, pitch, tap_drill, clr_fine, clr_medium, clr_coarse)
_M = {
    "M2": (3.8, 2.0, 1.5, 0.4, 1.6, 2.2, 2.4, 2.6),
    "M2.5": (4.5, 2.5, 2.0, 0.45, 2.05, 2.7, 2.9, 3.1),
    "M3": (5.5, 3.0, 2.5, 0.5, 2.5, 3.2, 3.4, 3.6),
    "M4": (7.0, 4.0, 3.0, 0.7, 3.3, 4.3, 4.5, 4.8),
    "M5": (8.5, 5.0, 4.0, 0.8, 4.2, 5.3, 5.5, 5.8),
    "M6": (10.0, 6.0, 5.0, 1.0, 5.0, 6.4, 6.6, 7.0),
    "M8": (13.0, 8.0, 6.0, 1.25, 6.8, 8.4, 9.0, 10.0),
    "M10": (16.0, 10.0, 8.0, 1.5, 8.5, 10.5, 11.0, 12.0),
    "M12": (18.0, 12.0, 10.0, 1.75, 10.2, 13.0, 13.5, 14.5),
}
# ISO 4032 hex nut style 1: across flats s, height m max
_NUT = {"M2": (4.0, 1.6), "M2.5": (5.0, 2.0), "M3": (5.5, 2.4), "M4": (7.0, 3.2), "M5": (8.0, 4.7), "M6": (10.0, 5.2),
        "M8": (13.0, 6.8), "M10": (16.0, 8.4), "M12": (18.0, 10.8)}
# ISO 7089 plain washer (normal series, product grade A): size -> (inner d1, outer d2, thickness h)
_WASHER = {"M2": (2.2, 5.0, 0.3), "M2.5": (2.7, 6.0, 0.5), "M3": (3.2, 7.0, 0.5), "M4": (4.3, 9.0, 0.8), "M5": (5.3, 10.0, 1.0),
           "M6": (6.4, 12.0, 1.6), "M8": (8.4, 16.0, 1.6), "M10": (10.5, 20.0, 2.0), "M12": (13.0, 24.0, 2.5)}
# preferred ISO 4762 / ISO 4017 nominal lengths (mm)
SCREW_LENGTHS = (4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120)
# heat-set (knurled brass) insert installation hole, assumed typical: size -> (ruthex hole d, depth, cnc_kitchen hole d, depth)
_HEATSET = {"M2": (3.2, 4.0, 3.2, 3.5), "M2.5": (3.6, 5.0, 3.6, 4.5), "M3": (4.0, 5.7, 4.0, 5.0), "M4": (5.6, 8.1, 5.6, 6.0),
            "M5": (6.4, 9.5, 6.4, 8.0), "M6": (8.0, 12.7, 8.0, 10.0), "M8": (10.1, 12.7, 10.0, 12.0)}
# deep-groove ball bearings, ISO 15 boundary dimensions: designation -> (bore d, outer D, width B)
_BEARING = {"623": (3, 10, 4), "624": (4, 13, 5), "625": (5, 16, 5), "626": (6, 19, 6), "607": (7, 19, 6), "608": (8, 22, 7),
            "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9), "6003": (17, 35, 10), "6004": (20, 42, 12),
            "6005": (25, 47, 12), "6006": (30, 55, 13), "6200": (10, 30, 9), "6201": (12, 32, 10), "6202": (15, 35, 11),
            "6203": (17, 40, 12), "6204": (20, 47, 14), "6205": (25, 52, 15), "6206": (30, 62, 16)}
# NEMA ICS 16 frames: face (square) mm, hole spacing, hole dia, pilot dia, pilot height, shaft dia, shaft length
_NEMA = {"17": dict(face_mm=42.3, hole_spacing_mm=31.0, hole_d_mm=3.0, hole_thread="M3", pilot_d_mm=22.0, pilot_h_mm=2.0,
                    shaft_d_mm=5.0, shaft_len_mm=24.0),
         "23": dict(face_mm=56.4, hole_spacing_mm=47.14, hole_d_mm=5.0, hole_thread="M5", pilot_d_mm=38.1, pilot_h_mm=1.6,
                    shaft_d_mm=6.35, shaft_len_mm=20.6)}
# T-slot extrusion hardware (assumed typical catalogue values, mm): profile series -> T-nut (length, width, height, screw), corner bracket (leg, width, thickness)
_EXTR_HW = {"2020": dict(tnut_l=10.0, tnut_w=10.0, tnut_h=3.5, screw="M5", br_leg=20.0, br_w=18.0, br_t=3.0),
            "3030": dict(tnut_l=14.0, tnut_w=15.0, tnut_h=5.0, screw="M6", br_leg=28.0, br_w=26.0, br_t=4.0),
            "4040": dict(tnut_l=18.0, tnut_w=20.0, tnut_h=6.5, screw="M8", br_leg=38.0, br_w=36.0, br_t=5.0)}
GT2_PITCH_MM = 2.0   # GT2 belt: 2 mm pitch, tooth height ~0.75 mm, belt widths 6/9/10 mm common (Gates GT2 catalogue)


def _msize(size) -> str:
    s = str(size).strip().upper()
    s = s if s.startswith("M") else "M" + s
    return s[:-2] if s.endswith(".0") else s


def lookup(kind: str, size=None, brand: str | None = None) -> dict:
    """kind: screw | clearance | tap_drill | nut | washer | heat_set | bearing | gt2 | nema. Returns a dict incl. 'source' and 'evidence'."""
    k = kind.lower()
    if k in ("screw", "iso4762", "clearance", "iso273", "tap_drill", "tap", "nut", "iso4032", "washer", "iso7089", "heat_set", "insert"):
        m = _msize(size)
        if m not in _M:
            raise ValueError(f"size {size!r} unsupported; have {list(_M)}")
        dk, hk, s, p, tap, cf, cm, cc = _M[m]
        if k in ("screw", "iso4762"):
            return dict(size=m, head_d_mm=dk, head_h_mm=hk, hex_key_mm=s, pitch_mm=p, source="ISO 4762 (nominal catalogue values)", evidence="calculated")
        if k in ("clearance", "iso273"):
            return dict(size=m, fine_mm=cf, medium_mm=cm, coarse_mm=cc, source="ISO 273 (fine/medium/coarse series)", evidence="calculated")
        if k in ("tap_drill", "tap"):
            return dict(size=m, tap_drill_mm=tap, pitch_mm=p, source="ISO 262/724 coarse thread, ~75 % thread engagement", evidence="calculated")
        if k in ("washer", "iso7089"):
            if m not in _WASHER:
                raise ValueError(f"washer {m} unsupported")
            d1, d2, h = _WASHER[m]
            return dict(size=m, inner_d_mm=d1, outer_d_mm=d2, thickness_mm=h, source="ISO 7089 plain washer, normal series", evidence="calculated")
        if k in ("nut", "iso4032"):
            if m not in _NUT:
                raise ValueError(f"nut {m} unsupported")
            sf, h = _NUT[m]
            return dict(size=m, across_flats_mm=sf, across_corners_mm=round(sf / math.cos(math.radians(30)), 2), height_mm=h,
                        source="ISO 4032 hex nut style 1", evidence="calculated")
        if m not in _HEATSET:
            raise ValueError(f"heat-set {m} unsupported; have {list(_HEATSET)}")
        r = _HEATSET[m]
        b = (brand or "ruthex").lower()
        if b not in ("ruthex", "cnc_kitchen"):
            raise ValueError("brand must be ruthex or cnc_kitchen")
        d, dep = (r[0], r[1]) if b == "ruthex" else (r[2], r[3])
        return dict(size=m, brand=b, hole_d_mm=d, hole_depth_mm=dep, source="vendor install guides, typical for PLA/PETG", evidence="assumed")
    if k == "bearing":
        key = str(size).strip().upper().removesuffix("-2RS").removesuffix("ZZ").removesuffix("2RS").strip()
        if key not in _BEARING:
            raise ValueError(f"bearing {size!r} unsupported; have {list(_BEARING)}")
        d, D, B = _BEARING[key]
        return dict(designation=key, bore_mm=d, outer_d_mm=D, width_mm=B, source="ISO 15 boundary dimensions, deep groove ball bearing", evidence="calculated")
    if k == "gt2":
        z = int(size)
        pd = z * GT2_PITCH_MM / math.pi
        return dict(teeth=z, pitch_mm=GT2_PITCH_MM, pitch_d_mm=round(pd, 3), outer_d_mm=round(pd - 0.254, 3),
                    belt_length_mm_for_teeth=z * GT2_PITCH_MM, belt_tooth_h_mm=0.75, source="Gates GT2 profile (pitch line offset 0.254 mm)", evidence="calculated")
    if k == "nema":
        n = str(size).upper().replace("NEMA", "").strip()
        if n not in _NEMA:
            raise ValueError(f"NEMA {size!r} unsupported; have {sorted(_NEMA)}")
        return dict(frame=n, **_NEMA[n], source="NEMA ICS 16 / typical motor datasheets (rounded)", evidence="calculated")
    if k in ("tnut", "corner_bracket"):
        key = str(size).strip()
        if key not in _EXTR_HW:
            raise ValueError(f"extrusion hardware {size!r} unsupported; have {list(_EXTR_HW)}")
        return dict(size=key, **_EXTR_HW[key], source="typical manufacturer catalogue (assumed); verify against your supplier", evidence="assumed")
    raise ValueError("kind must be screw, clearance, tap_drill, nut, heat_set, bearing, gt2 or nema")


def hole_advice(d: float) -> str | None:
    """Advice when a hole of diameter d sits between a fastener's nominal size and its ISO 273 fine clearance (screw will not pass)."""
    for name, row in _M.items():
        nom, fine = float(name[1:]), row[5]
        if nom <= d < fine - 1e-9:
            return (f"hole {d:.3g} mm is below the ISO 273 fine clearance {fine} mm for {name} (medium {row[6]} mm): an {name} screw will not pass; "
                    f"use {row[6]} mm, or {row[4]} mm if it is a tapped hole [ISO 273/262]")
    return None


# ---- build123d generators (lazy import; simplified: no thread, hex socket for screws) ----
def screw(size, length: float):
    """ISO 4762 screw: head top face at z = k, head underside at z = 0, shank down to z = -length."""
    from build123d import Align, Cylinder, Pos, RegularPolygon, extrude
    r = lookup("screw", size)
    m = _msize(size)
    head = Cylinder(r["head_d_mm"] / 2, r["head_h_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN))
    sock = Pos(0, 0, r["head_h_mm"] * 0.4) * extrude(RegularPolygon(r["hex_key_mm"] / math.sqrt(3), 6), amount=r["head_h_mm"])
    shank = Pos(0, 0, -length) * Cylinder(float(m[1:]) / 2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))
    s = (head - sock) + shank
    s.label = f"ISO4762_{m}x{length:g}"
    return s


def nut(size):
    """ISO 4032 hex nut centred on z in [0, m], bore = nominal diameter."""
    from build123d import Cylinder, Align, RegularPolygon, extrude
    r = lookup("nut", size)
    body = extrude(RegularPolygon(r["across_flats_mm"] / math.sqrt(3), 6), amount=r["height_mm"])
    bore = Cylinder(float(_msize(size)[1:]) / 2, r["height_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN))
    n = body - bore
    n.label = f"ISO4032_{_msize(size)}"
    return n


def washer(size):
    """ISO 7089 plain washer, z in [0, h]."""
    from build123d import Align, Cylinder
    r = lookup("washer", size)
    w = (Cylinder(r["outer_d_mm"] / 2, r["thickness_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN))
         - Cylinder(r["inner_d_mm"] / 2, r["thickness_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN)))
    w.label = f"ISO7089_{_msize(size)}"
    return w


def bearing(designation):
    """Deep-groove ball bearing as a plain ring (bore, outer D, width), z in [0, B]."""
    from build123d import Align, Cylinder
    r = lookup("bearing", designation)
    ring = (Cylinder(r["outer_d_mm"] / 2, r["width_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN))
            - Cylinder(r["bore_mm"] / 2, r["width_mm"], align=(Align.CENTER, Align.CENTER, Align.MIN)))
    ring.label = f"bearing_{r['designation']}"
    return ring


def tnut(series="2020"):
    """Slot T-nut block (simplified, unthreaded): x length, y width across the slot, z in [0, h]."""
    from build123d import Align, Box
    r = lookup("tnut", series)
    n = Box(r["tnut_l"], r["tnut_w"], r["tnut_h"], align=(Align.CENTER, Align.CENTER, Align.MIN))
    n.label = f"tnut_{series}"
    return n


def corner_bracket(series="2020"):
    """L corner bracket: leg A along +x on z in [0, t], leg B up +z at x in [0, t]; width centred on y."""
    from build123d import Align, Box
    r = lookup("corner_bracket", series)
    leg, w, t = r["br_leg"], r["br_w"], r["br_t"]
    m = (Align.MIN, Align.CENTER, Align.MIN)
    b = Box(leg, w, t, align=m) + Box(t, w, leg, align=m)
    b.label = f"corner_bracket_{series}"
    return b
