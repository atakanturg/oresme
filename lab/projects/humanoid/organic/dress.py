"""Organic dressing of the mate-solved unified humanoid.

The mate solver positions the original engineering parts ("chassis": pockets, plates, beams, actuator envelopes) exactly as in
lab/projects/humanoid/unified.  `outers(U)` builds, per kinematic link, an organic outer skin in the SAME world frame (lofted superellipse
sections that CONTAIN the link's chassis + actuators and are clamped away from every neighbouring part); `finish(U, outs)` turns them into
printable hollow parts:

    part = skin shell (wall W)  U  chassis (trimmed to the skin for hollow boxes)  U  bulkheads / ribs  -  every actuator  -  neighbours

so every joint axis, actuator envelope, mate, URDF origin and the contact sole box are unchanged; only visual geometry, mass, COM, inertia move.
Proportions follow organic.CANON scaled to the figure height (report in `proportions`)."""
from __future__ import annotations

import math

import numpy as np
from build123d import Box, Compound, Cylinder, Pos, Solid, Sphere

from oresme.tools import organic as OG

BIG = 420.0
WALL = 1.6
GAP = 1.2
SIDES = ("left", "right")
VERBOSE = False
WARN = []
ONLY = None             # debug: only build these job names
OVERSHOOT = []          # per loft: mm by which the surface leaves its sections' box (see organic.loft_extent_check)


def bb(s):
    b = s.bounding_box()
    return np.array([b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z])


def _interp(table, s):
    xs = [q[0] for q in table]
    return [float(np.interp(s, xs, [q[i] for q in table])) for i in range(1, len(table[0]))]


class Ctx:
    """Handy views of the solved assembly U (shapes in world frame)."""

    def __init__(self, U):
        self.U = U
        self.S, self.P = U["shapes"], U["parts"]
        for k, (dx, dy) in {"battery": (0.0, -55.5), "controller": (-25.0, 42.5), "head_electronics": (-8.0, -12.5)}.items():
            if k in self.S and not getattr(self.S[k], "_relaid", False):          # re-lay out the lumps (same masses): a slim torso / symmetric head can contain them
                sh = Pos(dx, dy, 0.0) * self.S[k]
                sh.label = k
                sh._relaid = True
                self.S[k] = sh
        self.items = set(U["meta"]["items"])
        self.link = {k: self.P[k]["link"] for k in self.S}
        self.H = max(bb(s)[5] for s in self.S.values()) - min(bb(s)[4] for s in self.S.values())
        self.acts = {k: s for k, s in self.S.items() if k.startswith("act_")}
        self.orig = {k: np.array(v, float) for k, v in U["origin"].items()}
        self.joints = {j.name: j for j in U["meta"]["joints"]}

    def of_link(self, ln, chassis=True, acts=True, items=True):
        out = []
        for k, s in self.S.items():
            if self.link[k] != ln:
                continue
            if k.startswith("act_"):
                if acts:
                    out.append(s)
            elif k in self.items:
                if items:
                    out.append(s)
            elif chassis:
                out.append(s)
        return out

    def others(self, ln, extra_skip=()):
        return [s for k, s in self.S.items() if self.link[k] != ln and k not in extra_skip]


def _stations(z0, z1, step=11.0):
    n = max(int(round((z1 - z0) / step)) + 1, 5)
    return np.linspace(z0, z1, n)


def limb(core, avoid, axis, z0, z1, canon, margin=3.0, avoid_secs=(), caps=(6.0, 6.0), n_exp=2.4, step=11.0, smooth_w=2, corner_k=None):
    st = _stations(z0, z1, step)
    secs = OG.fit_sections(core, avoid, axis, st, margin, GAP, avoid_secs, canon, smooth_w=smooth_w, n_exp=n_exp, corner_k=corner_k)
    o = OG.loft(OG.with_caps(secs, caps[0], caps[1]), axis, n_exp)
    OVERSHOOT.append(OG.loft_extent_check(o, secs, axis))
    return o, secs


def prof(z_prox, z_dist, base, belly, belly_at, top=1.0, bottom=0.8):
    """canon(s) -> (a, b) round-ish limb whose radius follows the muscle profile; z_prox is the proximal end (the larger-z end for hanging limbs)."""
    def f(s):
        t = (z_prox - s) / (z_prox - z_dist)
        r = OG.muscle_profile(min(max(t, 0.0), 1.0), base, belly, belly_at, top, bottom)
        return (r, r)
    return f


def outers(C: Ctx, verbose=False):
    """{part name: Solid} organic outer skins in world coords for the links that carry one, built in priority order."""
    H = C.H
    cd = OG.canon_dims(H)
    out, meta = {}, {}
    done = []                                           # (name, secs) of finished outers: later skins keep clear of them

    def avoid_for(ln, extra=()):
        return C.others(ln) + list(extra)

    def secs_for(ln):
        return [q for k, q in done if k != ln]

    # ---------------------------------------------------------------- base: pelvis + torso as one continuous body, later split at the waist line
    base_core = [s for k, s in C.S.items() if C.link[k] == "base" and k in ("battery", "controller")] + [C.S[k] for k in C.acts if C.link[k] == "base"]
    z_bot = bb(C.S["pelvis"])[4] - 2.5
    z_top_t = bb(C.S["torso"])[5]
    z_neck = 147.0
    # chassis contributions: pelvis box walls are NOT core (they are replaced); core = items + actuators + shoulder/neck/hip pockets
    zones = []
    for k, s in C.acts.items():
        if C.link[k] == "base":
            zones.append(OG.inflate_box(s, 6.0))
    pocket = []
    for nm in ("pelvis", "torso"):
        for z in zones:
            try:
                p = C.S[nm] & z
                if p is not None and float(p.volume) > 1:
                    pocket.append(p)
            except Exception:
                pass
    pocket = [(q & Box(600, 600, 292.0)) if bb(q)[5] > 150 else q for q in pocket]      # neck cradle cut off at z=146
    core_base = base_core + pocket
    sec_t = OG.torso_sections(z_bot, 146.0, waist_w=146.0, chest_w=208.0, hip_w=186.0, depth=100.0, n=14, waist_at=0.32)
    tab = [(q[0], q[1], q[2], q[3], q[4]) for q in sec_t if q[0] <= 137.0]
    top = tab[-1]
    tab += [(142.0, top[1], 0.0, top[3] * 0.96, top[4] * 0.93), (147.0, top[1], 0.0, top[3] * 0.86, top[4] * 0.74)]      # trapezius / shoulder slope

    def canon_base(s):
        cu, cv, a, b = _interp(tab, s)
        return (cu, 0.0, a, b)
    outer_base, secs_base = limb(core_base, [s for k, s in C.S.items() if C.link[k] != "base" and not k.startswith("act_")] + [s for k, s in C.acts.items() if C.link[k] != "base"],
                                 "z", z_bot, z_neck, canon_base, margin=3.0, avoid_secs=[], caps=(0.0, 0.0), n_exp=2.7, step=9.0, smooth_w=1, corner_k=1.12)
    out["base"] = outer_base
    meta["base_secs"] = secs_base
    meta["base_pockets"] = pocket
    done.append(("base", secs_base))

    # ---------------------------------------------------------------- limbs (both sides)
    SPEC = {}
    for sn in SIDES:
        p = lambda s: f"{sn}_{s}"
        # hip stack
        SPEC[p("hipyaw_link")] = dict(canon="hip", margin=3.0, caps=(14, 14))
        SPEC[p("hiproll_link")] = dict(canon="hip", margin=3.0, caps=(12, 10))
        SPEC[p("thigh")] = dict(canon="thigh", margin=2.5, caps=(10, 8))
        SPEC[p("shank")] = dict(canon="shank", margin=2.5, caps=(8, 8))
        SPEC[p("ankle_link")] = dict(canon=None, margin=3.0, caps=(6, 8))
        SPEC[p("shoulder_link")] = dict(canon="shoulder", margin=3.0, caps=(10, 8))
        SPEC[p("uarm")] = dict(canon="uarm", margin=2.5, caps=(8, 8))
        SPEC[p("farm")] = dict(canon="farm", margin=2.5, caps=(8, 6))
    order = []
    for sn in SIDES:
        for s in ("hipyaw_link", "hiproll_link", "thigh", "shank", "ankle_link", "shoulder_link", "uarm", "farm"):
            order.append(f"{sn}_{s}")
    for ln in order:
        spec = SPEC[ln]
        core = C.of_link(ln)
        if ln.endswith("farm"):                         # hand block is replaced by an organic hand: forearm skin stops at the wrist
            zw = C.orig[ln][2] - 100.0 - 2.0
            core = [c & (Pos(0, 0, zw + 400) * Box(600, 600, 800)) for c in core]
        z0 = min(bb(c)[4] for c in core)
        z1 = max(bb(c)[5] for c in core)
        if ln.endswith("farm"):
            z0 = zw
        z0 += spec["caps"][0] * 0.6
        z1 -= spec["caps"][1] * 0.6
        kind = spec["canon"]
        canon = None
        if kind == "thigh":
            canon = prof(z1, z0, 0.5 * cd["thigh_d"] * 1.18, 1.16, 0.30, 1.0, 0.72)
        elif kind == "shank":
            canon = prof(z1, z0, 0.5 * cd["calf_d"] * 1.22, 1.22, 0.24, 0.92, 0.60)
        elif kind == "hip":                              # glute / hip-ball form: round and generous
            canon = lambda s: (34.0, 34.0)
        elif kind == "shoulder":
            canon = lambda s: (float(24.0 + 7.0 * np.clip((s - 70.0) / 40.0, 0, 1) ** 1.5),) * 2          # deltoid cap over the shoulder actuator
        elif kind == "uarm":
            canon = prof(z1, z0, 0.5 * cd["uarm_d"] * 1.0, 1.06, 0.25, 1.0, 0.82)
        elif kind == "farm":
            canon = prof(z1, z0, 0.5 * cd["farm_d"] * 1.1, 1.10, 0.15, 1.0, 0.60)
        o, secs = limb(core, avoid_for(ln), "z", z0, z1, canon, margin=spec["margin"], avoid_secs=secs_for(ln), caps=spec["caps"])
        out[ln] = o
        meta[ln] = secs
        done.append((ln, secs))
        if verbose:
            print("outer", ln, round(float(o.volume) / 1000, 1), "cm3")
    return out, meta


def more_outers(C: Ctx, out, meta, done_secs):
    """head, feet and hands (added to `out` / `meta`)."""
    cd = OG.canon_dims(C.H)
    S = C.S
    base_secs = meta["base_secs"]
    # ---------------- head (pure designed profile; no fit: the electronics lump is re-centred instead, see dress())
    z_chin, z_top = 158.0, 258.0
    hs = OG.head_sections(z_chin, z_top - z_chin, width=92.0, depth=96.0, x_off=0.0)
    out["head"], meta["head"] = OG.loft(hs, "z", 2.3), hs
    # ---------------- feet
    for sn in SIDES:
        ln = f"{sn}_foot"
        sole = C.U["meta"]["sole"]
        c0 = C.orig[ln] + np.array(sole["centre"])
        sx, sy, sz = sole["size"]
        z_top_sole = c0[2] + sz / 2
        ch = S[ln]
        upper = ch - (Pos(*c0) * Box(sx + 2, sy + 2, sz))
        ank = [s for k, s in S.items() if (C.link[k] != ln) and (k.startswith(f"{sn}_ankle") or k in (f"act_{sn}_ankle_roll", f"act_{sn}_ankle_pitch"))]
        tabf = OG.foot_upper(c0[0] - sx / 2, c0[0] + sx / 2, z_top_sole, c0[1], sy * 0.98, 24.0)

        def canon_foot(s, tabf=tabf):
            u, v, a, b = _interp([(q[0], q[1], q[2], q[3], q[4]) for q in tabf], s)
            return (u, v, a, b)
        o, secs = limb([upper], ank, "x", c0[0] - sx / 2 + 6, c0[0] + sx / 2 - 6, canon_foot, margin=2.5, caps=(6.0, 8.0), n_exp=2.6, step=10.0, smooth_w=1)
        out[ln], meta[ln] = o, secs
        meta[ln + "_sole"] = (c0, (sx, sy, sz))
    # ---------------- hands (built directly in world frame; fused into the forearm part later)
    for sn in SIDES:
        ln = f"{sn}_farm"
        sec = meta[ln]
        zw = sec[0][0]
        wx, wy = sec[0][1], sec[0][2]
        side = 1 if sn == "left" else -1
        out[f"{sn}_hand"] = OG.hand((wx, wy, zw + 4.0), length=cd["hand_length"], palm_w=0.4 * cd["hand_length"], palm_t=0.26 * cd["hand_length"], side=side)
    return out, meta


# ====================================================================================================================== finishing
def _acts_overlapping(C, solid, pad=0.0):
    b = bb(solid)
    out = []
    for k, a in C.acts.items():
        o = bb(a)
        if o[0] - pad < b[1] and o[1] + pad > b[0] and o[2] - pad < b[3] and o[3] + pad > b[2] and o[4] - pad < b[5] and o[5] + pad > b[4]:
            out.append(a)
    return out


def _fuse(shapes):
    """fuse overlapping pieces; if the plain fuse leaves an overlapping piece detached (OCC gives up on some free-form / planar contacts), retry
    with a fuzzy tolerance"""
    shapes = [x for x in shapes if x is not None]
    if not shapes:
        return None
    r = shapes[0]
    for x in shapes[1:]:
        n0 = len(r.solids())
        try:
            r2 = _fixed(r.fuse(x))
        except Exception:
            r2 = None
        bad = r2 is None or (not r2.is_valid) or float(r2.volume) < float(r.volume) * 0.99 or (len(r2.solids()) > n0 + len(x.solids()) - 1 and _overlaps(r, x))
        if bad:       # nudge the piece by a fraction of a mm: removes coincident-face degeneracies without changing the part meaningfully
            for dv in ((0, 0, 0.31), (0.27, 0, 0), (0, 0.23, 0), (0, 0, -0.29), (-0.21, 0.17, 0.13)):
                try:
                    r3 = _fixed(r.fuse(Pos(*dv) * x))
                    if r3 is not None and r3.is_valid and float(r3.volume) >= float(r.volume) * 0.99:
                        r2 = r3
                        break
                except Exception:
                    pass
        if r2 is not None and r2.is_valid and float(r2.volume) >= float(r.volume) * 0.99:
            r = r2
        else:
            WARN.append("fuse skipped a piece")
    return r


def _fixed(x):
    if x is None or x.is_valid:
        return x
    for fn in (lambda q: q.fix(), lambda q: q.clean(), lambda q: q.clean().fix()):
        try:
            y = fn(x)
            if y is not None and y.is_valid and float(y.volume) > 0:
                return y
        except Exception:
            pass
    return x


def _overlaps(a, b):
    try:
        v = a & b
        return v is not None and float(v.volume) > 0.5
    except Exception:
        return False


def _keep(shape, frac=0.03):
    """drop sliver fragments left by booleans (solids smaller than frac of the largest one)"""
    if shape is None:
        return None
    ss = list(shape.solids())
    if len(ss) <= 1:
        return shape
    vmax = max(float(x.volume) for x in ss)
    ks = [x for x in ss if float(x.volume) >= frac * vmax]
    return _fixed(ks[0]) if len(ks) == 1 else Compound(children=ks)


def _solids(shape):
    return [s for s in shape.solids()] if shape is not None else []


def dilate(job, d):
    """the job's outer skin grown by d (same stations): used to carve a clearance + wall out of lower-priority skins"""
    secs = [(q[0], q[1], q[2], q[3] + d, q[4] + d) for q in job["secs"]]
    c0, c1 = job["caps"]
    return OG.loft(OG.with_caps(secs, c0 + d if c0 else 0.0, c1 + d if c1 else 0.0), job["axis"], job["n"])


def make_shell(C, job, higher, hard, wall=WALL, gap=GAP):
    """skin of one link: (outer - clearance of higher-priority skins) - (cavity - their clearance + wall), minus every actuator / neighbouring
    frame that crosses it.  Multi-tool booleans only (sequential cuts on lofted skins gave invalid solids in OCC)."""
    outer, secs, caps, axis, n_exp = job["outer"], job["secs"], job["caps"], job["axis"], job["n"]
    cutters = list(_acts_overlapping(C, outer, 1.0)) + list(job.get("extra_cut", ()))
    hard = [h for h in hard if _near(h, outer)]
    inner = OG.loft(OG.with_caps(OG.shrink(secs, wall), max(caps[0] - wall, 1.0 if caps[0] else 0.0), max(caps[1] - wall, 1.0 if caps[1] else 0.0)), axis, n_exp)
    hi = [h for h in higher if _near(h["outer"], outer, gap + wall)]
    o2, c2 = outer, inner
    if hi:
        try:
            o2 = outer.cut(*[h["d1"] for h in hi])
            c2 = inner.cut(*[h["d2"] for h in hi])
        except Exception:
            o2, c2 = outer, inner
    x = o2 - c2
    ref = float(outer.volume - inner.volume)
    if float(x.volume) > 1.25 * ref:          # carving swallowed the cavity (-> solid blob): fall back to the plain skin, pairwise cuts fix overlaps later
        x = outer - inner
    tools = cutters + hard
    if tools:
        try:
            x = x.cut(*tools)
        except Exception:
            for t in tools:
                try:
                    x = x.cut(t)
                except Exception:
                    WARN.append(f"{job['name']}: a tool cut failed")
    return _keep(x)


def _near(a, b, pad=0.5):
    x, y = bb(a), bb(b)
    return x[0] < y[1] + pad and x[1] > y[0] - pad and x[2] < y[3] + pad and x[3] > y[2] - pad and x[4] < y[5] + pad and x[5] > y[4] - pad


def dress(C: Ctx, verbose=False):
    """Organic replacement shapes {label: Solid} for every printed part (actuators / items unchanged) and {label: link}."""
    out, meta = outers(C)
    out, meta = more_outers(C, out, meta, None)
    S = C.S
    new, link = {}, {}
    chas = {k: s for k, s in S.items() if not k.startswith("act_") and k not in C.items}
    log = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)

    def hard_for(ln):
        return [s for k, s in chas.items() if C.link[k] != ln]

    caps = {"hipyaw_link": (14, 14), "hiproll_link": (12, 10), "thigh": (10, 8), "shank": (8, 8), "ankle_link": (6, 8), "shoulder_link": (10, 8),
            "uarm": (8, 8), "farm": (8, 6)}
    pk = meta["base_pockets"]
    bs = meta["base_secs"]
    zs = 24.0
    zz = [q[0] for q in bs]
    mid = [zs] + [float(np.interp(zs, zz, [q[i] for q in bs])) for i in range(1, 5)]
    pel_secs = [q for q in bs if q[0] < zs - 1.0] + [tuple(mid)]
    tor_secs = [tuple(mid)] + [q for q in bs if q[0] > zs + 1.0]
    zc = lambda sh: 0.5 * (bb(sh)[4] + bb(sh)[5])
    def tie(pieces, o):
        """ribs from detached frame pieces (pockets) out to the skin so each printed part is ONE connected solid"""
        res = []
        for q in pieces:
            cy = 0.5 * (bb(q)[2] + bb(q)[3])
            dirs = (("y",) if cy > 40 else ("-y",)) if abs(cy) > 40 else ("x", "-x", "y", "-y")
            r = OG.anchor_ribs(q, o, dirs=dirs, height_frac=0.7)
            print("tie", [round(v) for v in bb(q)], dirs, None if r is None else round(float(r.volume))) if VERBOSE else None
            if r is not None:
                res.append(r)
        return res

    jobs = []
    o = OG.loft(pel_secs, "z", 2.7)
    jobs.append(dict(name="pelvis", link="base", outer=o, secs=pel_secs, caps=(0.0, 0.0), axis="z", n=2.7, frames=[q for q in pk if zc(q) < zs] + tie([q for q in pk if zc(q) < zs], o), hard_ln="base"))
    o = OG.loft(tor_secs, "z", 2.7)
    rb = [r for r in (OG.anchor_ribs(S[k], o, dirs=(("x", "y", "-y") if k == "battery" else ("-x", "y", "-y"))) for k in ("battery", "controller")) if r is not None]
    jobs.append(dict(name="torso", link="base", outer=o, secs=tor_secs, caps=(0.0, 0.0), axis="z", n=2.7, frames=[q for q in pk if zc(q) >= zs] + tie([q for q in pk if zc(q) >= zs], o) + rb, hard_ln="base"))
    nk = [(143.5, 0.0, 0.0, 29.5, 29.5), (157.0, 0.0, 0.0, 29.5, 29.5)]            # neck sleeve (static column round the neck actuator)
    jobs.append(dict(name="neck", link="base", outer=OG.loft(nk, "z", 2.2), secs=nk, caps=(0.0, 0.0), axis="z", n=2.2, frames=[], hard_ln="base"))
    hz = meta["head"]
    plate = S["head"] & (Pos(0, 0, 162.5 + 3.0) * Box(46, 46, 8.0))
    neck = Pos(0, 0, 150.0) * Cylinder(30.0, 25.0)                      # head must clear the static neck actuator column while yawing
    he = S["head_electronics"]          # already re-laid out in Ctx (centred in y, 8 mm back)
    new["head_electronics"], link["head_electronics"] = he, "head"
    hr = [r for r in (OG.anchor_ribs(he, out["head"]),) if r is not None]
    jobs.append(dict(name="head", link="head", outer=out["head"], secs=hz, caps=(0.0, 0.0), axis="z", n=2.3, frames=[plate] + tie([plate], out["head"]) + hr, hard_ln="head", extra_cut=[neck]))
    for sh in ("hipyaw_link", "hiproll_link", "thigh", "shank", "ankle_link"):
        for sn in SIDES:
            ln = f"{sn}_{sh}"
            jobs.append(dict(name=ln, link=ln, outer=out[ln], secs=meta[ln], caps=caps[sh], axis="z", n=2.4, frames=[chas[ln]], hard_ln=ln))
    for sn in SIDES:
        ln = f"{sn}_foot"
        c0, (sx, sy, sz) = meta[ln + "_sole"]
        top = c0[2] + sz / 2
        ssec = OG.foot_sole(c0[0] - sx / 2 + 8.0, c0[0] + sx / 2 - 10.0, c0[2] - sz / 2, sz, c0[1], sy)
        sole = OG.loft(OG.with_caps(ssec, 8.0, 10.0), "x", 3.6, 48)
        upper = chas[ln] - (Pos(*c0) * Box(sx + 2, sy + 2, sz))
        jobs.append(dict(name=ln, link=ln, outer=out[ln], secs=meta[ln], caps=(6.0, 8.0), axis="x", n=2.6, frames=[upper, sole], hard_ln=ln))
    for sh in ("shoulder_link", "uarm", "farm"):
        for sn in SIDES:
            ln = f"{sn}_{sh}"
            fr = [chas[ln]]
            if sh == "farm":
                zw = meta[ln][0][0]
                fr = [chas[ln] & (Pos(0, 0, zw + 400) * Box(600, 600, 800)), out[f"{sn}_hand"]]
            jobs.append(dict(name=ln, link=ln, outer=out[ln], secs=meta[ln], caps=caps[sh], axis="z", n=2.4, frames=fr, hard_ln=ln))
    for j in jobs:
        if ONLY and j["name"] not in ONLY:
            continue
        j["d1"] = dilate(j, GAP)
        j["d2"] = dilate(j, GAP + WALL)
    for k, j in enumerate(jobs):
        if ONLY and j["name"] not in ONLY:
            continue
        try:
            x = make_shell(C, j, [q for q in jobs[:k] if "d1" in q], hard_for(j["hard_ln"]))
        except Exception as e:           # a free-form boolean failed: retry without carving against higher-priority skins
            print("make_shell retry", j["name"], type(e).__name__, flush=True)
            x = make_shell(C, j, [], hard_for(j["hard_ln"]))
        pieces = [x] + [f for f in j["frames"] if f is not None]

        def finalize(p, label):
            """ribs / pockets were added after the cuts: remove anything that touches an actuator, electronics item or neighbouring frame (one multi-tool
            boolean; accepted only when the result stays valid and keeps > 92 % of the volume)"""
            tools = _acts_overlapping(C, p, 0.0) + [S[k] for k in C.items if _near(S[k], p, 0.0)] + [h for h in hard_for(j["hard_ln"]) if _near(h, p, 0.0)]
            tools += list(j.get("extra_cut", ()))
            if j["name"] == "head":
                tools = [t for t in tools if t is not S["head_electronics"]] + [new["head_electronics"]]
            if tools:
                try:
                    q = _keep(p.cut(*tools))
                    if q.is_valid and float(q.volume) > 0.92 * float(p.volume):
                        p = q
                    else:
                        WARN.append(f"{label}: final cut rejected")
                except Exception:
                    WARN.append(f"{label}: final cut failed")
            return p
        if j["name"] in ("torso", "pelvis"):   # wider than a 220 mm bed: two printable halves cut at the sagittal plane (same kinematic link); each piece is split BEFORE fusing
            halves = ([], [])
            for pc in pieces:
                lo, hi = OG.split_plane(pc, "y", 0.0)
                if lo is None and hi is None:
                    cy = 0.5 * (bb(pc)[2] + bb(pc)[3])
                    WARN.append(f"{j['name']}: a piece could not be split, assigned whole to one side")
                    (halves[0] if cy < 0 else halves[1]).append(pc)
                else:
                    if lo is not None:
                        halves[0].append(lo)
                    if hi is not None:
                        halves[1].append(hi)
            for side, nm, hs in (("right", j["name"] + "_right", halves[0]), ("left", j["name"] + "_left", halves[1])):
                ph = finalize(_keep(_fuse(hs)), nm)
                new[nm], link[nm] = ph, "base"
                log("part", nm, round(float(ph.volume) / 1000, 1), "solids", len(ph.solids()))
            j["part"] = None
        else:
            p = finalize(_keep(_fuse(pieces)), j["name"])
            j["part"] = p
            log("part", j["name"], round(float(p.volume) / 1000, 1), "shell", round(float(x.volume) / 1000, 1), "frames", [round(float(f.volume) / 1000, 1) for f in j["frames"] if f is not None], "solids", len(p.solids()))
            new[j["name"]], link[j["name"]] = p, j["link"]
        out[j["name"]] = j["outer"]
    # ---- last-resort pairwise resolution: any remaining overlap (other parts, actuators, electronics) is cut out of the lower-priority part
    order = list(new.keys())
    obst = {k: v for k, v in S.items() if k.startswith("act_") or k in C.items}
    obst["head_electronics"] = new.get("head_electronics", obst.get("head_electronics"))
    for idx, k in enumerate(order):
        if k in C.items:
            continue
        p = new[k]
        if p is None:
            print('EMPTY PART', k, flush=True)
            continue
        tools = []
        for ok_, ov in list(obst.items()) + [(j, new[j]) for j in order[:idx] if j not in C.items]:
            if ov is None or ok_ == k or not _near(ov, p, 0.0):
                continue
            if _overlaps(p, ov):
                tools.append(ov)
        if tools:
            try:
                q = _keep(p.cut(*tools))
                if q.is_valid and float(q.volume) > 0.5 * float(p.volume):
                    new[k] = q
                else:
                    WARN.append(f"{k}: pairwise resolve rejected")
            except Exception:
                WARN.append(f"{k}: pairwise resolve failed")
    return new, link, out, meta
