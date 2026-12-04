"""Articulated humanoid hand + 2-DOF wrist + servo forearm (tendon driven, print-in-pin).
World: +Z = fingers, +X = thumb/index side, +Y = dorsal (palm faces -Y). Palm body starts at z=0, MCP axes near z=88. Flexion = + rotation about +X.
Every phalanx: tongue (proximal, rounded lug on neck) + fork (distal, two ears) hinged by a separate printed/steel pin (radial clearance 0.2 mm);
palmar tendon guide (bar with 1.7 mm hole) and dorsal elastic-return guide (bar with 1.2 mm hole + knot pocket); TPU fingertip pad bonded in a pocket."""
import math, os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cxlib import *

asm = A.Assembly("complex_hand")
HK = 0.43                      # half-height / width of a phalanx
RE_PALM = 9.5                  # palm knuckle-edge half-height (round-over radius of the MCP ears)
CELL = 18.0                    # finger pitch
FING = {"index": dict(x=27.0, dz=-5.0, L=(44, 26, 26), w=(17, 15, 13.5, 11.5)),
        "middle": dict(x=9.0, dz=0.0, L=(47, 28, 27), w=(17.5, 15.5, 14, 12)),
        "ring": dict(x=-9.0, dz=-5.0, L=(43, 26, 26), w=(16.5, 14.5, 13, 11)),
        "pinky": dict(x=-27.0, dz=-13.0, L=(34, 20, 23), w=(15, 13, 11.5, 10))}
ZP = 88.0                      # palm length (wrist tab face -> middle MCP axis)
JN = ("mcp", "pip", "dip")
OUT = {"tendon": {}, "joints": [], "poses": {}}


def bh(W):
    return HK * W


# ---------------------------------------------------------------------------------------------- joint dimension tables
def joint_dims(w, n, parent0):
    """per hinge j (0 = first, parent = palm/boss): clevis dims, parent round radius, child neck radius, neck length s, swept radius rho"""
    out = []
    for j in range(n):
        if j == 0:
            cd, Re = parent0["cd"], parent0["Re"]
        else:
            cd, Re = clevis_dims(w[j]), bh(w[j])
        Rn = 0.78 * bh(w[j])
        s_ = Re + 0.6 + (parent0.get("extra", 0.0) if j == 0 else 0.0)
        out.append(dict(cd=cd, Re=Re, Rn=Rn, s=s_, rho=math.hypot(s_, Rn)))
    return out


def tip_caps(secs, Lt=8.3):
    q = secs[-1]
    out = list(secs)
    for u in (0.3, 0.55, 0.75, 0.9):
        sc = max(math.sqrt(1 - u * u), 0.25)
        out.append((q[0] + Lt * u, q[1], q[2], q[3] * sc, q[4] * sc))
    return out


def seg_secs(w, L, J, j, last):
    W0, W1 = w[j], w[j + 1]
    s_ = J[j]["s"]
    a0, a1 = W0 / 2, W1 / 2
    Re1 = bh(W1)
    zend = (L[j] - Re1 - 3.5) if not last else (L[j] - 7.5)
    zm = s_ + 0.45 * (zend - s_)
    f = 0.45
    sec = [(s_ - 0.4, 0, 0, a0 * 0.99, bh(W0) * 0.99),
           (zm, 0, 0.2, (a0 * (1 - f) + a1 * f) * 0.99, bh((a0 * (1 - f) + a1 * f) * 2) * 0.99)]
    if not last:
        sec += [(L[j] - Re1 - 3.5, 0, 0.1, a1 * 1.05, bh(W1) * 1.05), (L[j], 0, 0, a1, bh(W1)), (L[j] + Re1 + 0.6, 0, 0, a1, bh(W1))]
        return sec
    W2 = w[n_last(w)]
    sec += [(L[j] - 7.5, 0, 0.1, (a1 * 0.5 + W2 / 4) * 1.02, bh((a1 * 0.5 + W2 / 4) * 2))]
    return tip_caps(sec)


def n_last(w):
    return len(w) - 1


def build_chain(P0, dirv, axd, w, L, parent0, pins_first_len=None):
    """Chain of n segments from P0 along dirv. axd[j] = hinge axis (unit) at the start of segment j. Returns dict(J, pts, parts{seg}, pad, pins)."""
    n = len(L)
    dirv = unit(dirv)
    J = joint_dims(w, n, parent0)
    pts = [np.asarray(P0, float) + dirv * sum(L[:j]) for j in range(n)]
    res = dict(J=J, pts=pts, seg=[], pins=[], pad=None, frames=[], bars=[])
    for j in range(n):
        last = j == n - 1
        axs = unit(axd[j + 1]) if not last else unit(axd[j])
        Sfr = FR(pts[j], axs, dirv)
        phi = math.degrees(math.atan2(float(np.dot(np.cross(axs, unit(axd[j])), dirv)), float(np.dot(axs, unit(axd[j])))))
        secs = seg_secs(w, L, J, j, last)
        body = loft_z(secs, 2.4, 36) & (Pos(0, 0, secs[0][0] + 150.0) * Box(300, 300, 300))     # trim spline overshoot behind the first section
        tg = Rot(Z=phi) * tongue(None, J[j]["Rn"], J[j]["cd"], J[j]["s"])
        body = body.fuse(tg)
        if not last:
            body = fork_apply(body, Location((0, 0, L[j])), bh(w[j + 1]), J[j + 1]["cd"], J[j + 1]["rho"])
        cdj = J[j]["cd"]
        body = body - (Rot(Z=phi) * cylx(cdj["bore_r"], -cdj["tt"] / 2 - 1, cdj["tt"] / 2 + 1))
        ps0, ps1 = bh(w[j]) + 1.4, bh(w[j + 1]) + 1.4
        qs0, qs1 = bh(w[j]) + 1.0, bh(w[j + 1]) + 1.0
        yp = lambda z_: -(ps0 + (ps1 - ps0) * z_ / L[j])
        yq = lambda z_: (qs0 + (qs1 - qs0) * z_ / L[j])
        zs = 12.5
        ze = 16.5 if last else max(16.5, L[j] - 12.5)
        ze2 = L[j] - 5.0 if last else ze
        bar = rod((0, yp(zs), zs), (0, yp(ze), ze), 2.3).fuse(Pos(0, yp(zs), zs) * Sphere(2.3)).fuse(Pos(0, yp(ze), ze) * Sphere(2.3))
        bar2 = rod((0, yq(zs), zs), (0, yq(ze2), ze2), 1.8).fuse(Pos(0, yq(zs), zs) * Sphere(1.8)).fuse(Pos(0, yq(ze2), ze2) * Sphere(1.8))
        body = body.fuse(bar).fuse(bar2)
        body = body - rod((0, yp(zs), zs), (0, yp(ze), ze), 0.85, ext=3.0) - rod((0, yq(zs), zs), (0, yq(ze2), ze2), 0.6, ext=3.0)
        if last:
            body = body - (Pos(0, -9.0, 16.2) * (Rot(X=90) * Cylinder(1.25, 24)))                    # tendon knot seat
            body = body - (Pos(0, yq(ze2) + 0.5, L[j] - 5.0) * Box(3.2, 6.5, 3.2))                     # elastic knot pocket (opens dorsal)
            sp_ = [(q[0], q[1], q[2] - 0.8, q[3], q[4] + 1.6) for q in secs]
            region = Pos(0, -16.3, 17.6 + 20) * Box(50, 27.8, 40)                                       # y <= -2.4, z >= 17.6
            pad = single(loft_z(sp_, 2.4, 36) & region)
            body = body - single(loft_z(secs, 2.4, 36) & region)
            pad = single(pad - body)                                                                # pad = exact complement of the pocket (no overlap)
            res["pad"] = pad.moved(Sfr)
        res["bars"].append(dict(zs=zs, ze=ze, ze2=ze2, ps0=ps0, ps1=ps1, qs0=qs0, qs1=qs1, L=L[j]))
        res["seg"].append(single(body).moved(Sfr))
        res["pins"].append(pin_solid(FR(pts[j], axd[j], dirv), cdj, length=pins_first_len if (j == 0 and pins_first_len) else None))
        res["frames"].append(dict(point=pts[j], axis=unit(axd[j]), dir=dirv))
    return res


NM = ["proximal", "middle", "distal"]
FD = {}
for k, sp in FING.items():
    FD[k] = build_chain([sp["x"], 0, ZP + sp["dz"]], (0, 0, 1), [(1, 0, 0)] * 3, sp["w"], sp["L"], dict(cd=clevis_dims(CELL, d=3.2), Re=RE_PALM), pins_first_len=CELL - 0.6)
    for j in range(3):
        asm.add(f"{k}_{NM[j]}_phalanx", FD[k]["seg"][j], material="PLA")
        asm.add(f"{k}_pin_{JN[j]}", FD[k]["pins"][j], material="Steel-4140")
    asm.add(f"{k}_tip_pad", FD[k]["pad"], material="TPU")

if os.environ.get("HAND_STAGE") != "1":
    exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "design_b.py")).read())
else:
    result = asm.compound()
