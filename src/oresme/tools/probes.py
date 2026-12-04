"""Requirement-derived GEOMETRY PROBES (CADTests-style): deterministic tests synthesized by CODE from the stated requirements and run on the BUILT STEP.

The design agent never writes these. `derive()` reads requirement-like text (the prompt / user-stated requirements) and emits harness-owned probe
entries (kind "probes", consumed by harness/cases.py like every other case); `probe_measurements()` re-imports the built STEP in a fresh worker
process (this file is its own worker: `python probes.py STEP PROBES_JSON FIXTURES_JSON`) and measures every probe on the B-rep / tessellation.
Each probe yields `probe_ok@ID` (1/0, gated by a requirement ==1) and, when meaningful, `probe_value@ID` (the number behind the verdict).

Probe kinds: hole (diameter + position + optional through/blind + optional face), hole_count, boss, bbox, wall_min, symmetry, clearance (to a
fixture), mount_pattern (holes/standoffs line up with a fixture's holes). Positions are measured from the bbox MIN corner of the design (like
`features`), except mount_pattern/clearance which use world coordinates (fixtures are placed in the world).

HONEST LIMITS. Hole/boss detection uses full-circumference cylindrical B-rep faces with axis along X/Y/Z only (no tilted or conical/countersunk
holes, no slots). wall_min is the shortest material run of axis-parallel rays on a tessellated mesh (a grid, so it can miss the thinnest spot, and
over-reads on sloped walls: an UPPER bound). The text->probe parser is regex-based and covers common phrasings only; whatever it cannot parse stays
a manual check. Default numbers that did not come from the prompt (ISO 273 medium clearance diameters, the 6 mm mounting-hole cutoff, matching
tolerances) are LIBRARY-TYPICAL / UNVERIFIED, recalled from memory, not read from a standards text."""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

AXES = {"x": 0, "y": 1, "z": 2}
# ISO 273 "medium" clearance hole diameters (mm) for metric screws: RECALLED, UNVERIFIED (library-typical)
ISO273_MEDIUM = {"m2": 2.4, "m2.5": 2.9, "m3": 3.4, "m4": 4.5, "m5": 5.5, "m6": 6.6, "m8": 9.0}
MOUNT_MAX_D_MM = 6.0       # fixture holes up to this diameter count as "mounting holes" (assumed cutoff)
DEFAULT_TOL_MM = 0.3       # positional / diameter matching tolerance when the prompt gives none (assumed)
_N = r"(\d+(?:\.\d+)?)"
_NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10}


# ================================================================== worker side (build123d)
def _cylinders(shape) -> list[dict]:
    """Full-circumference cylindrical faces with a cardinal axis, merged per (axis, u, v, r): [{axis,u,v,d,lo,hi,kind}] (u,v in world coords)."""
    from build123d import GeomType
    groups: dict[tuple, dict] = {}
    for f in shape.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        ax = f.axis_of_rotation
        d = [ax.direction.X, ax.direction.Y, ax.direction.Z]
        k = max(range(3), key=lambda i: abs(d[i]))
        if abs(d[k]) < 0.999:
            continue
        o = [ax.position.X, ax.position.Y, ax.position.Z]
        other = [i for i in range(3) if i != k]
        r = float(f.radius)
        bb = f.bounding_box()
        lo, hi = (bb.min.X, bb.min.Y, bb.min.Z)[k], (bb.max.X, bb.max.Y, bb.max.Z)[k]
        key = (k, round(o[other[0]], 2), round(o[other[1]], 2), round(r, 2))
        g = groups.setdefault(key, {"axis": k, "u": o[other[0]], "v": o[other[1]], "r": r, "lo": lo, "hi": hi, "area": 0.0})
        g["lo"], g["hi"] = min(g["lo"], lo), max(g["hi"], hi)
        g["area"] += float(f.area)
    out = []
    for g in groups.values():
        length = g["hi"] - g["lo"]
        if length <= 1e-6 or g["area"] < 0.9 * 2 * math.pi * g["r"] * length:     # fillets / arcs / slots are not holes or bosses
            continue
        k = g["axis"]
        p = [0.0, 0.0, 0.0]
        other = [i for i in range(3) if i != k]
        p[other[0]], p[other[1]], p[k] = g["u"], g["v"], (g["lo"] + g["hi"]) / 2
        inside = bool(shape.is_inside(tuple(p)))
        out.append({"axis": k, "u": g["u"], "v": g["v"], "d": 2 * g["r"], "lo": g["lo"], "hi": g["hi"], "kind": "boss" if inside else "hole"})
    return out


def _through(shape, c: dict, bb_lo, bb_hi) -> bool:
    """No material anywhere along the hole axis across the whole body (sampled)."""
    k = c["axis"]
    other = [i for i in range(3) if i != k]
    n = 25
    for i in range(n + 1):
        p = [0.0, 0.0, 0.0]
        p[other[0]], p[other[1]] = c["u"], c["v"]
        p[k] = bb_lo[k] + (bb_hi[k] - bb_lo[k]) * (0.001 + 0.998 * i / n)
        if shape.is_inside(tuple(p)):
            return False
    return True


def _rel(c: dict, lo) -> tuple[float, float]:
    other = [i for i in range(3) if i != c["axis"]]
    return c["u"] - lo[other[0]], c["v"] - lo[other[1]]


def _axes_of(p: dict) -> list[int]:
    a = str(p.get("axis", "z")).lower()
    return [0, 1, 2] if a in ("any", "*") else [AXES.get(a, 2)]


def _hole_probe(shape, cyls, p, lo, hi) -> tuple[bool, float | None, str]:
    want = "boss" if p["kind"] == "boss" else "hole"
    tol = float(p.get("tol", DEFAULT_TOL_MM))
    dtol = max(tol, 0.2)
    best, best_err = None, None
    for c in cyls:
        if c["kind"] != want or c["axis"] not in _axes_of(p) or abs(c["d"] - p["d"]) > dtol:
            continue
        if p.get("x") is not None:
            u, v = _rel(c, lo)
            err = max(abs(u - p["x"]), abs(v - p["y"]))
        else:
            err = 0.0
        if p.get("face") in ("min", "max"):
            k = c["axis"]
            edge = lo[k] if p["face"] == "min" else hi[k]
            if abs((c["lo"] if p["face"] == "min" else c["hi"]) - edge) > 0.05:
                continue
        if p.get("through") is not None and want == "hole" and _through(shape, c, lo, hi) != bool(p["through"]):
            continue
        if best_err is None or err < best_err:
            best, best_err = c, err
    if best is None:
        return False, None, f"no {want} of diameter {p['d']:g}±{dtol:g} mm" + (f" within {tol:g} mm of ({p['x']:g}, {p['y']:g})" if p.get("x") is not None else "") + " found"
    ok = best_err <= tol
    return ok, float(best_err), f"nearest {want} d={best['d']:.3f} position error {best_err:.3f} mm (tol {tol:g})"


def _wall_min(mesh, p) -> tuple[float | None, str]:
    import numpy as np
    lo, hi = mesh.bounds
    axes = [0, 1, 2] if str(p.get("axis", "all")).lower() in ("all", "any") else _axes_of(p)
    best = None
    n = int(p.get("grid", 48))
    for k in axes:
        o = [i for i in range(3) if i != k]
        us = np.linspace(lo[o[0]], hi[o[0]], n + 2)[1:-1]
        vs = np.linspace(lo[o[1]], hi[o[1]], n + 2)[1:-1]
        U, V = np.meshgrid(us, vs)
        org = np.zeros((U.size, 3))
        org[:, o[0]], org[:, o[1]], org[:, k] = U.ravel(), V.ravel(), lo[k] - 1.0
        dirs = np.zeros_like(org)
        dirs[:, k] = 1.0
        loc, ridx, _ = mesh.ray.intersects_location(org, dirs, multiple_hits=True)
        for ri in np.unique(ridx):
            z = np.sort(loc[ridx == ri][:, k])
            z = z[np.concatenate([[True], np.diff(z) > 1e-6])]       # drop duplicate hits on shared edges
            if len(z) % 2:
                continue
            seg = z[1::2] - z[0::2]
            seg = seg[seg > 1e-3]
            if seg.size and (best is None or seg.min() < best):
                best = float(seg.min())
    return best, "shortest material run of axis-parallel rays on a tessellated mesh (grid sampling; upper bound on the true thinnest wall)"


def _symmetry(shape, p, lo, hi) -> tuple[float | None, str]:
    from build123d import Plane, mirror
    k = AXES[p["axis"]]
    c = [0.0, 0.0, 0.0]
    c[k] = (lo[k] + hi[k]) / 2
    nrm = [0.0, 0.0, 0.0]
    nrm[k] = 1.0
    pl = Plane(origin=tuple(c), z_dir=tuple(nrm))
    m = mirror(shape, about=pl)
    inter = shape.intersect(m)
    v = float(shape.volume)
    ov = float(sum(s.volume for s in inter.solids())) if inter is not None else 0.0
    return (ov / v if v > 0 else None), f"volume of (shape ∩ its mirror about the bbox mid-plane normal to {p['axis']}) / volume"


def _find_fixture(fixtures: dict, word: str):
    w = re.sub(r"[^a-z0-9]", "", str(word).lower())
    for name, s in fixtures.items():
        n = re.sub(r"[^a-z0-9]", "", name.lower())
        if w and (w in n or n in w):
            return name, s
    if len(fixtures) == 1:
        return next(iter(fixtures.items()))
    return None, None


def run_probes(step: str, probes: list[dict], fixtures: list[dict]) -> dict[str, float]:
    """Worker body: -> {"probe_ok@ID": 0/1, "probe_value@ID": x}. A probe that cannot be evaluated is OMITTED (reported unmeasured, never passed)."""
    import tempfile

    from build123d import Pos, export_stl, import_step
    shape = import_step(step)
    bb = shape.bounding_box()
    lo, hi = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
    fx = {}
    for f in fixtures:
        s = Pos(*f.get("pos", [0, 0, 0])) * import_step(f["step"])
        fx[f["name"]] = s
    cyls = None
    mesh = None
    out: dict[str, float] = {}
    notes: dict[str, str] = {}
    for p in probes:
        pid, kind = p["id"], p["kind"]
        try:
            if kind in ("hole", "boss", "pocket"):
                cyls = cyls if cyls is not None else _cylinders(shape)
                q = {**p, "kind": "hole", "through": False} if kind == "pocket" else p
                ok, val, note = _hole_probe(shape, cyls, q, lo, hi)
                out[f"probe_ok@{pid}"] = 1.0 if ok else 0.0
                if val is not None:
                    out[f"probe_value@{pid}"] = val
            elif kind == "hole_count":
                cyls = cyls if cyls is not None else _cylinders(shape)
                dtol = float(p.get("tol", DEFAULT_TOL_MM))
                n = sum(1 for c in cyls if c["kind"] == "hole" and c["axis"] in _axes_of(p) and abs(c["d"] - p["d"]) <= dtol)
                out[f"probe_ok@{pid}"] = 1.0 if n >= int(p["n"]) else 0.0
                out[f"probe_value@{pid}"] = float(n)
            elif kind == "bbox":
                dims = sorted([hi[i] - lo[i] for i in range(3)])
                lim = sorted(float(x) for x in p["limit"])
                lim += [float("inf")] * (3 - len(lim))
                over = max(d - l for d, l in zip(dims, sorted(lim)))
                out[f"probe_ok@{pid}"] = 1.0 if over <= float(p.get("tol", 0.05)) else 0.0
                out[f"probe_value@{pid}"] = float(over)
            elif kind == "wall_min":
                if mesh is None:
                    import trimesh
                    with tempfile.TemporaryDirectory() as d:
                        export_stl(shape, str(Path(d) / "m.stl"), tolerance=0.05, angular_tolerance=0.2)
                        mesh = trimesh.load_mesh(Path(d) / "m.stl")
                v, note = _wall_min(mesh, p)
                if v is not None:
                    out[f"probe_ok@{pid}"] = 1.0 if v >= float(p["min"]) - 1e-6 else 0.0
                    out[f"probe_value@{pid}"] = v
            elif kind == "symmetry":
                v, note = _symmetry(shape, p, lo, hi)
                if v is not None:
                    out[f"probe_ok@{pid}"] = 1.0 if v >= 1.0 - float(p.get("tol_frac", 0.005)) else 0.0
                    out[f"probe_value@{pid}"] = v
            elif kind == "clearance":
                name, s = _find_fixture(fx, p["fixture"])
                if s is not None:
                    inter = shape.intersect(s)
                    ov = float(sum(x.volume for x in inter.solids())) if inter is not None else 0.0
                    d = 0.0 if ov > 1e-9 else float(shape.distance_to(s))
                    out[f"probe_ok@{pid}"] = 1.0 if d >= float(p["min"]) - 1e-6 else 0.0
                    out[f"probe_value@{pid}"] = d
            elif kind == "mount_pattern":
                name, s = _find_fixture(fx, p["fixture"])
                if s is not None:
                    cyls = cyls if cyls is not None else _cylinders(shape)
                    tol = float(p.get("tol", DEFAULT_TOL_MM))
                    ax = _axes_of(p)[0]
                    fh = [c for c in _cylinders(s) if c["kind"] == "hole" and c["axis"] == ax and c["d"] <= float(p.get("max_d", MOUNT_MAX_D_MM))]
                    if fh:
                        hit = 0
                        for h in fh:
                            hit += any(c["axis"] == ax and max(abs(c["u"] - h["u"]), abs(c["v"] - h["v"])) <= tol
                                       and (c["kind"] == "boss" or c["d"] >= h["d"] - tol) for c in cyls)
                        out[f"probe_ok@{pid}"] = 1.0 if hit == len(fh) else 0.0
                        out[f"probe_value@{pid}"] = hit / len(fh)
        except Exception as e:       # noqa: BLE001 - a failing probe is unmeasured, never silently passed
            sys.stderr.write(f"probe {pid} failed: {type(e).__name__}: {e}\n")
    return out


# ================================================================== host side
def probe_measurements(step: Path, probes: list[dict], fixtures: list[dict] | None = None, timeout: float = 120):
    """Run the harness-owned probes on a built STEP in a separate CAD-worker process. -> [Measurement] (probe_ok@ID / probe_value@ID)."""
    from oresme.harness.requirements import Evidence
    from oresme.harness.validation import Measurement
    if not probes:
        return []
    fx = [{**f, "step": str(Path(f["step"]).resolve())} for f in fixtures or []]
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(Path(step).resolve()), json.dumps(probes), json.dumps(fx)],
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-1500:] or f"probe worker exit {proc.returncode}")
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    src = {"hole": "B-rep cylindrical-face probe", "boss": "B-rep cylindrical-face probe", "pocket": "B-rep cylindrical-face probe",
           "hole_count": "B-rep cylindrical-face count", "bbox": "B-rep bounding box (orientation-agnostic sorted dims)",
           "wall_min": "ray sections on tessellated mesh (grid; upper bound)", "symmetry": "B-rep mirror intersection volume",
           "clearance": "B-rep distance to fixture", "mount_pattern": "B-rep hole/standoff positions vs fixture holes"}
    kinds = {p["id"]: p["kind"] for p in probes}
    return [Measurement(k, float(v), Evidence.CALCULATED, "probe: " + src.get(kinds.get(k.partition("@")[2]), "geometry probe")) for k, v in data.items()]


# ================================================================== requirement text -> probes
def _num(w: str) -> int | None:
    w = w.lower()
    return int(w) if w.isdigit() else _NUMW.get(w)


def _entry(pid: str, probe: dict, text: str, prov: str, basis: str) -> dict:
    return {"kind": "probes", "id": pid, "case": {"id": pid, **probe}, "object": "prompt", "where": [], "provenance": prov,
            "source": "tools/probes.py:derive", "basis": basis, "params": {},
            "reqs": [{"text": text, "metric": f"probe_ok@{pid}", "comparator": "==", "target": 1.0, "unit": ""}]}


def derive(text: str) -> list[dict]:
    """Requirement-like text -> harness-owned probe entries (pure, deterministic). Only numbers present in the text (or the labelled ISO 273 table
    for 'M3 holes') are used; nothing is invented. Sentences the patterns do not recognise yield no probe."""
    low = text.lower().replace("×", "x").replace("⌀", "diameter ").replace("ø", "diameter ")
    entries: list[dict] = []
    seen: set = set()

    def add(key, pid_stub, probe, req_text, prov="user_stated", basis=""):
        if key in seen:
            return
        seen.add(key)
        entries.append(_entry(f"pr_{pid_stub}{sum(1 for e in entries if e['id'].startswith('pr_' + pid_stub)) + 1}", probe, req_text, prov, basis or "numbers stated in the request"))

    for sent in re.split(r"(?<!\d)\.|\.(?!\d)|[;\n]", low):
        face = "max" if re.search(r"\btop (face|surface|side)\b", sent) else "min" if re.search(r"\b(bottom|underside) (face|surface|side)\b", sent) else None
        # --- hole of diameter D at (x, y)
        for m in re.finditer(rf"{_N}\s*mm\s*(?:diameter\s*|dia\.?\s*)?(?:(through|blind)[- ]?)?holes?\s*(?:at|@)\s*\(?\s*(?:x\s*=?\s*)?(-?{_N[1:-1]})\s*(?:mm)?\s*[, ]\s*(?:y\s*=?\s*)?(-?{_N[1:-1]})", sent):
            d, thr, x, y = float(m.group(1)), m.group(2), float(m.group(3)), float(m.group(4))
            p = {"kind": "hole", "d": d, "x": x, "y": y, "tol": DEFAULT_TOL_MM, "axis": "z", **({"through": thr == "through"} if thr else {}), **({"face": face} if face else {})}
            add(("hole", d, x, y), "hole", p, f"a {d:g} mm hole at ({x:g}, {y:g}) mm from the part's min corner" + (f" on the {'top' if face == 'max' else 'bottom'} face" if face else ""))
        for m in re.finditer(rf"hole[^.;]{{0,24}}?(?:diameter|dia)\s*(?:of\s*)?{_N}\s*mm[^.;]{{0,20}}?(?:at|@)\s*\(?\s*(?:x\s*=?\s*)?(-?{_N[1:-1]})\s*(?:mm)?\s*[, ]\s*(?:y\s*=?\s*)?(-?{_N[1:-1]})", sent):
            d, x, y = float(m.group(1)), float(m.group(2)), float(m.group(3))
            p = {"kind": "hole", "d": d, "x": x, "y": y, "tol": DEFAULT_TOL_MM, "axis": "z", **({"face": face} if face else {})}
            add(("hole", d, x, y), "hole", p, f"a {d:g} mm hole at ({x:g}, {y:g}) mm from the part's min corner")
        # --- N holes of diameter D  /  N M3 holes
        for m in re.finditer(rf"\b(\d+|one|two|three|four|five|six|eight|ten)\s+(?:x\s*)?(?:{_N}\s*mm\s*(?:diameter\s*)?|(m\d(?:\.5)?)\s*)(?:through[- ]?|mounting\s*|clearance\s*)?holes?\b", sent):
            n = _num(m.group(1))
            if not n:
                continue
            if m.group(2):
                d, prov, basis = float(m.group(2)), "user_stated", "count and diameter stated in the request"
            elif m.group(3) in ISO273_MEDIUM:
                d, prov, basis = ISO273_MEDIUM[m.group(3)], "domain_default", f"{m.group(3).upper()} clearance diameter {ISO273_MEDIUM[m.group(3)]:g} mm from the ISO 273 medium series (recalled, UNVERIFIED)"
            else:
                continue
            add(("hole_count", d, n), "holes", {"kind": "hole_count", "n": n, "d": d, "tol": 0.3 if m.group(3) else DEFAULT_TOL_MM, "axis": "any"},
                f"at least {n} holes of diameter {d:g} mm", prov, basis)
        for m in re.finditer(rf"\b(\d+|one|two|three|four|five|six|eight|ten)\s+(?:through[- ]?|mounting\s*|clearance\s*)?holes?\s*(?:of|with)\s*(?:a\s*)?(?:diameter\s*(?:of\s*)?)?{_N}\s*mm", sent):
            n, d = _num(m.group(1)), float(m.group(2))
            if n:
                add(("hole_count", d, n), "holes", {"kind": "hole_count", "n": n, "d": d, "tol": DEFAULT_TOL_MM, "axis": "any"}, f"at least {n} holes of diameter {d:g} mm")
        # --- boss / standoff / pocket
        for m in re.finditer(rf"{_N}\s*mm\s*(?:diameter\s*)?(boss|standoff|post|pocket|blind hole|counterbore)(?:\s*(?:at|@)\s*\(?\s*(-?{_N[1:-1]})\s*(?:mm)?\s*[, ]\s*(-?{_N[1:-1]}))?", sent):
            d, kind = float(m.group(1)), "boss" if m.group(2) in ("boss", "standoff", "post") else "pocket"
            p = {"kind": kind, "d": d, "tol": DEFAULT_TOL_MM, "axis": "z", **({"x": float(m.group(3)), "y": float(m.group(4))} if m.group(3) else {})}
            add((kind, d, m.group(3), m.group(4)), kind, p, f"a {d:g} mm {m.group(2)}" + (f" at ({m.group(3)}, {m.group(4)}) mm" if m.group(3) else ""))
        # --- wall thickness
        for pat in (rf"walls?(?: thickness)?\s*(?:of\s*)?(?:at least|>=|>|minimum of|min\.?|no (?:less|thinner) than|not (?:less|thinner) than)\s*{_N}\s*mm",
                    rf"(?:minimum|min\.?) wall(?: thickness)?\s*(?:of\s*|=\s*|:\s*)?{_N}\s*mm", rf"{_N}\s*mm\s*(?:minimum|min\.?)\s*wall", rf"walls?\s*(?:at least|>=)?\s*{_N}\s*mm\s*thick"):
            for m in re.finditer(pat, sent):
                t = float(m.group(1))
                add(("wall", t), "wall", {"kind": "wall_min", "min": t, "axis": "all"}, f"every wall at least {t:g} mm thick (ray sections)")
        # --- overall size limit
        for m in re.finditer(rf"(?:fit(?:s)? (?:within|in|inside)|no larger than|not larger than|(?:max(?:imum)? )?(?:size|dimensions?|envelope) (?:of|is|<=)|within|under|smaller than)\s*{_N}\s*(?:mm)?\s*x\s*{_N}\s*(?:mm)?(?:\s*x\s*{_N})?\s*mm", sent):
            lim = [float(g) for g in m.groups() if g]
            add(("bbox", tuple(lim)), "bbox", {"kind": "bbox", "limit": lim, "tol": 0.05}, "overall size within " + " x ".join(f"{v:g}" for v in lim) + " mm (axis-agnostic: sorted dimensions)")
        # --- clearance to a fixture
        for m in re.finditer(rf"{_N}\s*mm\s*(?:of\s*)?clearance\s*(?:to|from|around|above|below|between)\s*(?:the\s*)?([a-z][a-z0-9_ -]{{1,24}}?)(?=\s*(?:and\b|so\b|with\b|[,.;]|$))", sent):
            add(("clear", float(m.group(1)), m.group(2)), "clear", {"kind": "clearance", "min": float(m.group(1)), "fixture": m.group(2).strip()},
                f"at least {float(m.group(1)):g} mm clearance to the {m.group(2).strip()}")
        # --- symmetry
        for m in re.finditer(r"symmetr\w*\s*(?:about|across|around|on|in|along)\s*(?:the\s*)?(?:(xy|xz|yz)[- ]?plane|(x|y|z)\b(?![- ]?(?:axis)))", sent):
            ax = {"xy": "z", "xz": "y", "yz": "x"}.get(m.group(1) or "", m.group(2))
            add(("sym", ax), "sym", {"kind": "symmetry", "axis": ax, "tol_frac": 0.005}, f"mirror-symmetric about the mid-plane normal to {ax.upper()} (volume overlap >= 99.5 %)")
        # --- mounting pattern matches a fixture
        for m in re.finditer(r"(?:mounting|hole)s?\s*(?:pattern\s*)?(?:match(?:es|ing)?|align(?:s|ed)? with|line(?:s)? up with|fit(?:s)?)\s*(?:the\s*)?([a-z][a-z0-9_ -]{1,24}?)(?:'s|\s+holes|\s+mounting|\s*[,.;]|$)", sent):
            add(("mount", m.group(1).strip()), "mount", {"kind": "mount_pattern", "fixture": m.group(1).strip(), "tol": DEFAULT_TOL_MM, "axis": "z", "max_d": MOUNT_MAX_D_MM},
                f"mounting holes line up with the {m.group(1).strip()}'s holes", basis="fixture holes <= 6 mm count as mounting holes (assumed cutoff)")
    return entries


if __name__ == "__main__":      # worker entry: probes.py STEP PROBES_JSON FIXTURES_JSON -> one JSON line
    res = run_probes(sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3]) if len(sys.argv) > 3 else [])
    print(json.dumps(res))
