"""Detail / realism heuristic: pushes an agent away from the plainest geometry that technically satisfies a vague request.

HONESTY: `detail_score` is a deterministic QUALITY HEURISTIC about how much geometric structure a model has (distinct parts, faces,
rounds/chamfers, holes, materials, non-slab parts). It is NOT a correctness, strength, manufacturability or realism claim; a high
score can be gamed with decorative geometry and a low score can be right for a genuinely simple part. Expected-component matching is
by solid LABEL keywords, so it checks what the agent says it built, not that the geometry really is that component.

Pure functions (no heavy imports at module level) so the CAD worker, the rules and the tests can all use them."""
from __future__ import annotations

import math
import re

# metric names written by the CAD worker / harness (registered in harness/spec.py METRICS)
SLAB_MAX_FACES = 6
SCORE_WEIGHTS = {"parts": 25, "faces": 15, "features": 20, "holes": 10, "materials": 10, "non_slab": 20}   # sums to 100
GENERIC_PARTS_TARGET = 8
VAGUE_MIN_SCORE = 40.0           # generic advice threshold when no object class is known

SHOWPIECE_WORDS = ("impressive", "showpiece", "show piece", "show-piece", "realistic", "detailed", "believable", "premium", "professional",
                   "polished", "beautiful", "stunning", "cool", "nice", "awesome", "product", "consumer", "portfolio", "demo", "showcase",
                   "looks real", "lifelike", "high quality", "high-quality", "sleek", "complex")
PLAIN_WORDS = ("simple", "minimal", "minimalist", "basic", "plain", "bare", "rough", "quick and dirty", "placeholder", "proxy", "just a block",
               "just a plate", "single part", "one part", "as simple as possible", "no details")


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip()


# ---------------------------------------------------------------- geometry (runs in the CAD worker)
def analyze_solid(s, label: str, holes_fn=None) -> dict:
    """Per-solid structure counts from the B-rep. `holes_fn(shape) -> list[diameter]` counts concave cylindrical features."""
    from build123d import GeomType
    faces = list(s.faces())
    n = len(faces)
    kinds = {"planar": 0, "cyl": 0, "cone": 0, "torus": 0, "sphere": 0, "other": 0}
    partial_cyl = chamfer = 0
    for f in faces:
        gt = f.geom_type
        if gt == GeomType.PLANE:
            kinds["planar"] += 1
            try:
                nrm = f.normal_at(f.center())
                a = sorted(abs(x) for x in (nrm.X, nrm.Y, nrm.Z))
                if a[0] < 0.03 and abs(a[1] - 0.7071) < 0.03 and abs(a[2] - 0.7071) < 0.03:
                    chamfer += 1        # 45 degree bevel about a global axis (heuristic)
            except Exception:
                pass
        elif gt == GeomType.CYLINDER:
            kinds["cyl"] += 1
            try:
                ax = f.axis_of_rotation
                d = ax.direction
                ts = [v.center().dot(d) for v in f.vertices()]
                h = max(ts) - min(ts)
                if h > 1e-9 and f.area / (2 * math.pi * f.radius * h) < 0.95:
                    partial_cyl += 1    # a swept arc, not a full bore/pin: a fillet or round
            except Exception:
                pass
        elif gt == GeomType.CONE:
            kinds["cone"] += 1
            chamfer += 1
        elif gt == GeomType.TORUS:
            kinds["torus"] += 1
        elif gt == GeomType.SPHERE:
            kinds["sphere"] += 1
        else:
            kinds["other"] += 1
    holes = 0
    if holes_fn is not None:
        try:
            holes = len(holes_fn(s))
        except Exception:
            holes = 0
    vol = float(s.volume)
    fill = _fill_ratio(s, vol)
    plain_box = n <= SLAB_MAX_FACES and kinds["planar"] == n
    hw = bool(re.search(r"\b(screw|bolt|nut|washer|pin|standoff|spacer|rivet|bearing|dowel|o ring|magnet)\b", _norm(label)))
    near = (not plain_box) and not hw and ((fill >= 0.85 and n <= 10) or (n <= 4))   # standard hardware is legitimately simple
    return {"label": label, "faces": n, **kinds, "partial_cyl": partial_cyl, "fillets": partial_cyl + kinds["torus"], "chamfers": chamfer,
            "holes": holes, "fill": round(fill, 4), "volume": round(vol, 3), "slab": bool(plain_box), "near_slab": bool(near),
            "sig": [round(vol, 0), n, sorted(round(x, 0) for x in _bbox_dims(s))]}


def _bbox_dims(s) -> list[float]:
    b = s.bounding_box()
    return [b.size.X, b.size.Y, b.size.Z]


def _fill_ratio(s, vol: float) -> float:
    """Solid volume / volume of its bounding box (the better of axis-aligned and oriented, so a rotated bar is still seen as a slab)."""
    d = _bbox_dims(s)
    aabb = d[0] * d[1] * d[2]
    best = vol / aabb if aabb > 1e-12 else 1.0
    try:
        import numpy as np
        import trimesh
        v, t = s.tessellate(0.2)
        m = trimesh.Trimesh(np.array([[p.X, p.Y, p.Z] for p in v]), np.array(t), process=False)
        ov = float(m.bounding_box_oriented.volume)
        if ov > 1e-12:
            best = max(best, vol / ov)
    except Exception:
        pass
    return min(1.0, best)


# ---------------------------------------------------------------- scoring (pure)
def _frac(x: float, full: float) -> float:
    return 0.0 if full <= 0 else max(0.0, min(1.0, x / full))


def score_parts(parts: list[dict], n_materials: int = 1, parts_target: int = GENERIC_PARTS_TARGET) -> dict:
    """-> {metric: value} (all deterministic) for a list of analyze_solid() dicts. 0..100 `detail_score`; see SCORE_WEIGHTS."""
    n = len(parts)
    if n == 0:
        return {"detail_score": 0.0}
    distinct = len({json_sig(p["sig"]) for p in parts})
    faces = sum(p["faces"] for p in parts)
    rounds = sum(p["fillets"] + p["chamfers"] for p in parts)
    holes = sum(p["holes"] for p in parts)
    slabs = sum(1 for p in parts if p["slab"])
    near = sum(1 for p in parts if p["near_slab"])
    w = SCORE_WEIGHTS
    lo, hi = math.log10(6), math.log10(300)
    s_parts = w["parts"] * _frac(distinct - 1, parts_target - 1)
    s_faces = w["faces"] * _frac(math.log10(max(faces, 1)) - lo, hi - lo)
    s_feat = w["features"] * _frac(rounds / max(faces, 1), 0.15)
    s_holes = w["holes"] * _frac(holes, max(6, n))
    s_mat = w["materials"] * _frac(n_materials - 1, 2)
    s_slab = w["non_slab"] * max(0.0, 1.0 - (slabs + 0.5 * near) / n)
    return {
        "detail_score": round(s_parts + s_faces + s_feat + s_holes + s_mat + s_slab, 2),
        "detail_distinct_parts": float(distinct), "detail_face_count": float(faces), "detail_round_chamfer_faces": float(rounds),
        "detail_round_chamfer_ratio": round(rounds / max(faces, 1), 4),
        "detail_curved_face_ratio": round(sum(p["faces"] - p["planar"] for p in parts) / max(faces, 1), 4),
        "detail_hole_count": float(holes), "detail_material_count": float(n_materials),
        "detail_slab_count": float(slabs), "detail_slab_fraction": round(slabs / n, 4), "detail_near_slab_count": float(near),
        "detail_bbox_fill_mean": round(sum(p["fill"] for p in parts) / n, 4),
        "detail_breakdown": {"parts": round(s_parts, 1), "faces": round(s_faces, 1), "features": round(s_feat, 1), "holes": round(s_holes, 1),
                             "materials": round(s_mat, 1), "non_slab": round(s_slab, 1)},
    }


def json_sig(sig) -> str:
    return repr(sig)


# ---------------------------------------------------------------- object classes (defaults.json "detail" blocks)
def detail_spec(defaults: dict, obj: str) -> dict | None:
    return (defaults.get("objects", {}).get(obj) or {}).get("detail")


def classes_with_detail(defaults: dict) -> list[str]:
    return [o for o, od in defaults.get("objects", {}).items() if od.get("detail")]


def thresholds(defaults: dict, objects: list[str]) -> dict:
    """Primary (first non-generic) object with a detail block sets min_parts / min_score; every matched block contributes components."""
    blocks = [(o, detail_spec(defaults, o)) for o in objects if detail_spec(defaults, o)]
    specific = [b for b in blocks if not defaults["objects"][b[0]].get("generic")] or blocks
    if not specific:
        return {}
    o, d = specific[0]
    return {"objects": [b[0] for b in blocks], "primary": o, "min_parts": int(d.get("min_parts", 0)), "min_score": float(d.get("min_score", VAGUE_MIN_SCORE))}


def wants_detail(prompt: str, objects: list[str], defaults: dict) -> tuple[bool, str]:
    """Enable the optional hard `detail_min` gate? Only for a matched object class AND a vague / showpiece / consumer-product prompt,
    never when the user asked for something simple/minimal/plain. -> (enabled, reason)."""
    low = prompt.lower()
    if not any(detail_spec(defaults, o) for o in objects):
        return False, "no object class with a detail checklist matched"
    if any(re.search(rf"\b{re.escape(w)}\b", low) for w in PLAIN_WORDS):
        return False, "the prompt asks for something simple/plain/minimal"
    hit = next((w for w in SHOWPIECE_WORDS if re.search(rf"\b{re.escape(w)}\b", low)), None)
    if hit:
        return True, f"prompt says {hit!r}"
    words = low.split()
    explicit = len(re.findall(r"\d+(?:\.\d+)?\s*(?:mm|cm|m|kg|g|n|nm|v|w|a|deg|degrees)\b", low))
    if len(words) < 25 and explicit == 0:
        return True, "vague prompt (short, no stated dimensions or loads)"
    return False, "the prompt is specific (stated dimensions/loads) and does not ask for a showpiece"


# ---------------------------------------------------------------- expected components
def match_components(defaults: dict, objects: list[str], parts: list[dict]) -> dict:
    """Which checklist components does the current design have? Matching is by solid LABEL keywords (see module docstring); a matched part
    that is a plain slab does not count unless the component is `flat_ok`. -> {found, missing, per_object, unlabelled}"""
    labels = [(p, _norm(p["label"])) for p in parts]
    found, missing, per = [], [], {}
    seen = set()
    for o in objects:
        d = detail_spec(defaults, o)
        if not d:
            continue
        per[o] = {"found": [], "missing": []}
        for c in d.get("must_include", []):
            key = (c["name"].lower())
            if key in seen:
                continue
            seen.add(key)
            kws = [_norm(k) for k in c.get("any", [c["name"]])]
            hits = [p for p, lab in labels if any(k and k in lab for k in kws)]
            ok = [p for p in hits if c.get("flat_ok") or not p["slab"]]
            if ok:
                per[o]["found"].append(c["name"]); found.append(c["name"])
            else:
                why = "only matched by a plain slab" if hits else "no solid label mentions it"
                per[o]["missing"].append({"name": c["name"], "hint": c.get("hint", ""), "why": why}); missing.append(
                    {"name": c["name"], "object": o, "hint": c.get("hint", ""), "why": why, "labels": c.get("any", [])})
    unl = [p["label"] for p, lab in labels if re.fullmatch(r"s\d+|design|part\d*|solid\d*", lab or "design")]
    return {"found": found, "missing": missing, "per_object": per, "unlabelled": unl}


def component_metrics(m: dict) -> dict:
    tot = len(m["found"]) + len(m["missing"])
    return {"detail_components_expected": float(tot), "detail_components_found": float(len(m["found"])),
            "detail_components_missing": float(len(m["missing"])),
            "detail_components_found_fraction": round(len(m["found"]) / tot, 4) if tot else 1.0}


GENERIC_GUIDANCE = (
    "A real product has housings (not bare plates), fasteners (screws, nuts, standoffs, bearings), fillets and chamfers on edges, cable routes and strain reliefs, "
    "mounting features (bosses, ribs, pockets, slots, holes), and different parts made of different materials. Label every solid with what it IS "
    "(e.g. 'shoulder_servo', 'base_bearing', 'link1_ribbed') - the checker matches labels. Replace plain boxes by shaped parts: add fillets, ribs, pockets, bores.")


def render_report(stats: dict, comp: dict | None, thr: dict | None, parts: list[dict]) -> str:
    L = [f"detail_score = {stats['detail_score']:.1f} / 100 (QUALITY HEURISTIC, not a correctness claim; breakdown {stats['detail_breakdown']})",
         f"parts {len(parts)} ({stats['detail_distinct_parts']:.0f} distinct), faces {stats['detail_face_count']:.0f}, rounds+chamfers {stats['detail_round_chamfer_faces']:.0f}, "
         f"holes {stats['detail_hole_count']:.0f}, materials {stats['detail_material_count']:.0f}, mean bbox-fill {stats['detail_bbox_fill_mean']:.2f}"]
    slabs = [p["label"] for p in parts if p["slab"]]
    near = [p["label"] for p in parts if p["near_slab"]]
    if slabs:
        L.append(f"SLABS (plain boxes with <= {SLAB_MAX_FACES} faces): {', '.join(slabs)} - shape them (fillets, pockets, ribs, bores) or justify them")
    if near:
        L.append(f"near-slabs (very few faces / fill >= 0.85): {', '.join(near)}")
    if thr:
        L.append(f"object class {thr['objects']}: expects >= {thr['min_parts']} parts, score >= {thr['min_score']:g}")
    if comp is not None:
        if comp["missing"]:
            L.append("MISSING expected components (label a real solid with the name, do not just rename a box):")
            L += [f"  - {c['name']} [{c['object']}] ({c['why']}): {c['hint']}" for c in comp["missing"]]
        else:
            L.append("all expected components are present (by label)")
        if comp["found"]:
            L.append("present: " + ", ".join(comp["found"]))
        if comp["unlabelled"]:
            L.append(f"unlabelled solids (cannot be matched): {', '.join(comp['unlabelled'][:12])}")
    L.append(GENERIC_GUIDANCE)
    return "\n".join(L)
