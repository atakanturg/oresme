"""Inline-4 reciprocating engine mock-up (bore 40.5 x stroke 40, rod 70, pitch 50) with crankshaft (4 throws, 8 webs with counterweights, 5 ball mains),
I-beam connecting rods, pistons (bosses, ring grooves) with pins and rings, finned block with bulkheads, oil pan, head with chambers/valve guides, 8 valves
with springs and retainers, SOHC camshaft in bearing towers + caps, toothed timing drive (20T crank / 40T cam, belt), flywheel with ring gear, spark plugs,
intake/exhaust manifolds, head/pan/cover/manifold fasteners. Crank axis = x at y=z=0, cylinders along +z. Neutral pose: cylinders 1,4 at TDC, 2,3 at BDC.
Valves are modelled closed (not cam-driven); manifold flanges have no internal ports."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from _lib import *
from _armlib import hexp
import numpy as np
from scipy.spatial import ConvexHull

asm = A.Assembly("inline4_engine")
R_CR, L_ROD, PITCH = P["stroke_mm"] / 2, P["rod_length_mm"], P["pitch_mm"]
BORE_R = P["bore_mm"] / 2
XC = [-75.0, -25.0, 25.0, 75.0]
PHI = P["firing_crank_angles_deg"]
ZP = [R_CR if a == 0 else -R_CR for a in PHI]          # crank-pin z at neutral
ZS = [z + L_ROD for z in ZP]                           # small-end / wrist-pin z
XB = [-100.0, -50.0, 0.0, 50.0, 100.0]
YB, ZDECK, ZBOT = 50.0, 112.0, -42.0
ZC = 198.0

def cx(r, x0, x1, y=0.0, z=0.0, ri=0.0):
    c = Cylinder(r, x1 - x0, align=MIN)
    if ri:
        c = c - Cylinder(ri, x1 - x0, align=MIN)
    return Pos(x0, y, z) * Rot(Y=90) * c

# ---------------------------------------------------------------- block
blk = Pos(0, 0, (ZBOT + ZDECK) / 2) * Box(214, 2 * YB, ZDECK - ZBOT)
blk = try_chamfer(blk, lambda s: s.edges().filter_by(Axis.Z), 3.0)
for i in range(4):
    blk = blk - Pos(XC[i], 0, 32) * Cylinder(BORE_R, ZDECK - 32, align=MIN)
    blk = blk - Pos(XC[i], 0, (ZBOT + 32) / 2) * Box(36, 82, 32 - ZBOT)
for xb in XB:
    blk = blk - cx(23.5, xb - 7, xb + 7)
HB = [(x, s * 36.0) for x in XB for s in (-1, 1)]
for (x, y) in HB:
    blk = blk - Pos(x, y, ZDECK - 25) * Cylinder(5.0, 25, align=MIN)
PB = [(x, s * 45.5) for x in (-90, -54, -18, 18, 54, 90) for s in (-1, 1)]
for (x, y) in PB:
    blk = blk - Pos(x, y, ZBOT) * Cylinder(3.0, 11, align=MIN)
for k in range(11):                                    # cooling fins on both sides
    x = -100 + k * 20
    for s in (-1, 1):
        blk = blk + Pos(x, s * (YB + 6), 55) * Box(3, 12, 60)
asm.add("engine_block", blk, material="Al6061-T6")
for j, xb in enumerate(XB):
    asm.hardware("bearing", "6204", at=(xb - 7, 0, 0), direction="+x", label=f"main_bearing_{j+1}")

pan = Pos(0, 0, -52) * Box(214, 2 * YB, 20)
pan = pan - Pos(0, 0, -59 + 8.5) * Box(200, 80, 17)
pan = try_chamfer(pan, lambda s: s.edges().filter_by(Axis.Z), 3.0)
for (x, y) in PB:
    pan = pan - Pos(x, y, -62) * Cylinder(3.4, 20, align=MIN)
pan = pan - Pos(60, 0, -62) * Cylinder(5, 3, align=MIN)
asm.add("oil_pan", pan, material="Al5052-H32")
for k, (x, y) in enumerate(PB):
    asm.hardware("screw", "M6", 30, at=(x, y, -62), direction="+z", label=f"pan_bolt_{k+1}")
asm.add("drain_plug", Pos(60, 0, -62) * Cylinder(5, 3, align=MIN), material="Steel-S235")

# ---------------------------------------------------------------- crankshaft
def crank_solid():
    h = 0.0
    edges = [-128.0]
    for i in range(4):
        edges += [XC[i] - 7.3, XC[i] + 7.3]
    edges.append(134.0)
    sh = None
    for a, b in zip(edges[0::2], edges[1::2]):
        seg = Pos(0, 0, a) * Cylinder(10, b - a, align=MIN)
        sh = seg if sh is None else sh + seg
    sh = sh + Pos(0, 0, 108) * Cylinder(32, 6, align=MIN)           # flywheel flange (local z = global x)
    for i in range(4):
        zl = XC[i]
        px = -ZP[i]                                                     # local x of the pin
        pin = Pos(px, 0, zl - 7.3) * Cylinder(11, 14.6, align=MIN)
        sh = sh + pin
        pa = 0.0 if px > 0 else 180.0
        cwa = pa + 180.0
        pts = [(0.0, 0.0)] + [(28 * math.cos(math.radians(cwa + t)), 28 * math.sin(math.radians(cwa + t))) for t in range(-55, 56, 11)]
        for zz in (zl - 13.3, zl + 7.3):
            web = Pos(0, 0, zz) * Cylinder(15, 6, align=MIN) + stad((0, 0), (px, 0), 13, 6, zz) + prism(pts, 6, zz)
            sh = sh + web
    return (Rot(Y=90) * sh)
asm.add("crankshaft", crank_solid(), material="Steel-4140")

def rod_clean(i):
    zp, zs = ZP[i], ZS[i]
    body = cx(17, XC[i] - 7, XC[i] + 7, 0, zp) + cx(11, XC[i] - 7, XC[i] + 7, 0, zs)
    zb0, zb1 = zp + 12, zs - 6
    body = body + Pos(XC[i], 0, (zb0 + zb1) / 2) * Box(4, 13, zb1 - zb0)
    for s in (-1, 1):
        body = body + Pos(XC[i], s * 5.5, (zb0 + zb1) / 2) * Box(10, 3, zb1 - zb0)
    body = body - cx(11, XC[i] - 8, XC[i] + 8, 0, zp) - cx(7, XC[i] - 8, XC[i] + 8, 0, zs)
    return body

def piston(i):
    zs, x = ZS[i], XC[i]
    p = Pos(x, 0, zs - 18) * Cylinder(19.85, 36, align=MIN)
    p = p - Pos(x, 0, zs - 18) * Cylinder(16.5, 29.5, align=MIN)
    for zc in (15.0, 12.5):
        p = p - Pos(x, 0, zs + zc - 0.8) * (Cylinder(20, 1.6, align=MIN) - Cylinder(17.85, 1.6, align=MIN))
    for s in (-1, 1):
        boss = cx(9, x + s * 7.3 - (0 if s > 0 else 9.2), x + s * 7.3 + (9.2 if s > 0 else 0), 0, zs)
        p = p + boss
    p = p - cx(7, x - 17, x + 17, 0, zs)
    p = try_chamfer(p, lambda s: s.edges().filter_by(GeomType.CIRCLE).filter_by(lambda e: abs(e.center().Z - (zs + 18)) < 1e-3), 1.0)
    return p

mats_p = {}
for i in range(4):
    asm.add(f"rod_{i+1}", rod_clean(i), material="Ti-6Al-4V")
    asm.add(f"piston_{i+1}", piston(i), material="Al7075-T6")
    asm.add(f"wrist_pin_{i+1}", cx(7, XC[i] - 16, XC[i] + 16, 0, ZS[i]), material="SS316")
    for k, zc in enumerate((15.0, 12.5)):
        asm.add(f"ring_{i+1}_{k+1}", Pos(XC[i], 0, ZS[i] + zc - 0.7) * (Cylinder(20, 1.4, align=MIN) - Cylinder(18, 1.4, align=MIN)), material="Steel-1018")

# ---------------------------------------------------------------- head, gasket
HX = 112.0
gas = Pos(0, 0, ZDECK + 0.5) * Box(2 * 107, 2 * YB, 1.0)
for i in range(4):
    gas = gas - Pos(XC[i], 0, ZDECK) * Cylinder(21.5, 2, align=MIN)
for (x, y) in HB:
    gas = gas - Pos(x, y, ZDECK) * Cylinder(5.5, 2, align=MIN)
asm.add("head_gasket", gas, material="Copper-C110")
ZH0, ZH1 = ZDECK + 1.0, 160.0
head = Pos(0, 0, (ZH0 + ZH1) / 2) * Box(2 * HX, 2 * YB, ZH1 - ZH0)
head = try_chamfer(head, lambda s: s.edges().filter_by(Axis.Z), 3.0)
VX = [(XC[i] + d, 0) for i in range(4) for d in (-11, 11)]
for i in range(4):
    head = head - Pos(XC[i], 0, ZH0) * Cylinder(22, 6, align=MIN)                  # combustion chamber recess to z=119
    head = head - Pos(XC[i], 18, ZH0 + 6) * Cylinder(7.0, ZH1 - ZH0 - 6, align=MIN)    # spark plug well
for (x, y) in VX:
    head = head - Pos(x, y, ZH0 + 6) * Cylinder(2.5, ZH1 - ZH0 - 6, align=MIN)     # valve guide bore
for (x, y) in HB:
    head = head - Pos(x, y, ZH0) * Cylinder(5.5, ZH1 - ZH0, align=MIN) - Pos(x, y, ZH1 - 10.1) * Cylinder(8.5, 10.1, align=MIN)
for k in range(5):                                      # cast-in cooling slots on the side faces
    for s in (-1, 1):
        head = head - Pos(-80 + k * 40, s * YB, 135) * Box(22, 3, 14)
asm.add("cylinder_head", head, material="Al7075-T6")
for k, (x, y) in enumerate(HB):
    asm.hardware("screw", "M10", 60, at=(x, y, ZH1 - 10.1), direction="-z", label=f"head_bolt_{k+1}")

# valves + springs + retainers
for k, (x, y) in enumerate(VX):
    ex = (k % 2 == 1)
    v = Pos(x, y, 117) * Cylinder(8.5, 2, align=MIN) + Pos(x, y, 119) * Cylinder(2.5, 60, align=MIN)
    asm.add(f"{'exhaust' if ex else 'intake'}_valve_{k//2+1}{'b' if ex else 'a'}", v, material="SS316" if ex else "SS304")
    asm.add(f"valve_spring_{k+1}", Pos(x, y, ZH1) * (Cylinder(7, 14, align=MIN) - Cylinder(5.5, 14, align=MIN)), material="Steel-4140")
    asm.add(f"valve_retainer_{k+1}", Pos(x, y, ZH1 + 14) * (Cylinder(7.4, 2.5, align=MIN) - Cylinder(2.5, 2.5, align=MIN)), material="Al6061-T6")
# spark plugs
for i in range(4):
    x, y = XC[i], 18.0
    plug = Cylinder(7, ZH1 - ZH0 - 6, align=MIN) + Pos(0, 0, ZH1 - ZH0 - 6) * hexp(16, 8)
    plug = plug - Cylinder(3.0, ZH1 - ZH0 + 2, align=MIN)
    asm.add(f"spark_plug_{i+1}", Pos(x, y, ZH0 + 6) * plug, material="Steel-S235")
    asm.add(f"plug_insulator_{i+1}", Pos(x, y, ZH0 + 6) * Cylinder(3.0, ZH1 + 8 - ZH0 - 6 + 16, align=MIN) + Pos(x, y, ZH1 + 8) * Cylinder(4.5, 14, align=MIN), material="G10-FR4")

# camshaft, bearings, towers, caps
cam = cx(10, -128, 106, 0, ZC)
for k, (x, y) in enumerate(VX):
    ang = (k * 67) % 360
    cam = cam + cx(14, x - 4, x + 4, 3.0 * math.cos(math.radians(ang)), ZC + 3.0 * math.sin(math.radians(ang)))
asm.add("camshaft", cam, material="Steel-1018")
for j, xb in enumerate(XB):
    asm.hardware("bearing", "6004", at=(xb - 6, 0, ZC), direction="+x", label=f"cam_bearing_{j+1}")
tw = None
for xb in XB:
    t = Pos(xb, 0, (ZH1 + ZC) / 2) * Box(12, 52, ZC - ZH1)
    tw = t if tw is None else tw + t
tw = tw + Pos(0, -30, ZH1 + 3) * Box(214, 10, 6)
for xb in XB:
    tw = tw - cx(21, xb - 7, xb + 7, 0, ZC)
asm.add("cam_carrier", tw, material="Al6063-T5")
cp = None
for xb in XB:
    t = Pos(xb, 0, ZC + 12.5) * Box(12, 52, 25)
    cp = t if cp is None else cp + t
cp = cp + Pos(0, -30, ZC + 20) * Box(214, 10, 10)
for xb in XB:
    cp = cp - cx(21, xb - 7, xb + 7, 0, ZC)
asm.add("cam_caps", cp, material="Al6063-T5")
for xb in XB:
    for s in (-1, 1):
        pass

# valve cover (hollow shell) + oil cap
cov = Pos(0, 0, (ZH1 + ZC + 34) / 2) * Box(222, 2 * YB, ZC + 34 - ZH1) - Pos(0, 0, (ZH1 + ZC + 34 - 3) / 2 - 0.0) * Box(216, 2 * YB - 6, ZC + 34 - 3 - ZH1)
cov = cov - Pos(0, 0, ZH1) * Box(216, 2 * YB - 6, 0.0001) if False else cov
cov = try_chamfer(cov, lambda s: s.edges().filter_by(Axis.Z), 3.0)
cov = cov - Pos(40, 0, ZC + 34 - 3) * Cylinder(14, 3, align=MIN) - cx(10.6, -112, -107, 0, ZC)
asm.add("valve_cover", cov, material="Mg-AZ31B")
asm.add("oil_filler_cap", Pos(40, 0, ZC + 34 - 3) * Cylinder(14, 3, align=MIN) + Pos(40, 0, ZC + 34) * Cylinder(16, 5, align=MIN), material="TPU")

# timing drive
asm.add("crank_sprocket", Pos(-126, 0, 0) * Rot(Y=90) * spur_gear(20, 2, 12, bore=20), material="Al6061-T6")
asm.add("cam_sprocket", Pos(-126, 0, ZC) * Rot(Y=90) * spur_gear(40, 2, 12, bore=20), material="Al6061-T6")
def hull_pts(r1, r2, off):
    pts = []
    for a in range(0, 360, 5):
        pts.append((-(r1 + off) * math.sin(math.radians(a)) * 0 - (0 + (r1 + off) * math.sin(math.radians(a))), (r1 + off) * math.cos(math.radians(a))))
        pts.append((-(ZC + (r2 + off) * math.sin(math.radians(a))), (r2 + off) * math.cos(math.radians(a))))
    pts = np.array(pts)
    h = ConvexHull(pts)
    return [tuple(pts[k]) for k in h.vertices]
bo = prism(hull_pts(22, 42, 3.2), 10, 0)
bi = prism(hull_pts(22, 42, 0.5), 10, 0)
belt = Pos(-125, 0, 0) * Rot(Y=90) * (bo - bi)
asm.add("timing_belt", belt, material="EPDM")

# flywheel
fwb = Pos(114, 0, 0) * Rot(Y=90) * (spur_gear(60, 2, 16, bore=20))
for i in range(6):
    a = math.radians(60 * i)
    fwb = fwb - Pos(114, 24 * math.cos(a), 24 * math.sin(a)) * Rot(Y=90) * Cylinder(3.4, 16, align=MIN)
for i in range(3):                                      # lightening holes
    a = math.radians(60 + 120 * i)
    fwb = fwb - Pos(114, 42 * math.cos(a), 42 * math.sin(a)) * Rot(Y=90) * Cylinder(10, 16, align=MIN)
asm.add("flywheel", fwb, material="Steel-S235")
for i in range(6):
    a = math.radians(60 * i)
    asm.hardware("screw", "M6", 12, at=(130, 24 * math.cos(a), 24 * math.sin(a)), direction="-x", label=f"flywheel_bolt_{i+1}")

# manifolds
fl_in = Pos(0, -YB - 3, 135) * Box(200, 6, 34)
for i in range(4):
    fl_in = fl_in - Pos(XC[i], -YB - 3, 135) * Rot(X=90) * Cylinder(8, 6, align=CEN)
for s in (-1, 1):
    pass
run = None
for i in range(4):
    t = cylx(11, (XC[i], -YB - 6, 135), (XC[i], -YB - 55, 135), ri=8)
    run = t if run is None else run + t
plen = cx(18, -95, 95, -YB - 55, 135, ri=15)
asm.add("intake_manifold", fl_in + run + plen, material="Al6063-T5")
fl_ex = Pos(0, YB + 3, 135) * Box(200, 6, 34)
for i in range(4):
    fl_ex = fl_ex - Pos(XC[i], YB + 3, 135) * Rot(X=90) * Cylinder(8, 6, align=CEN)
run2 = None
for i in range(4):
    t = cylx(10, (XC[i], YB + 6, 135), (XC[i], YB + 40, 135), ri=7.5)
    run2 = t if run2 is None else run2 + t
coll = cx(13, -90, 150, YB + 40, 135, ri=10.5)
asm.add("exhaust_manifold", fl_ex + run2 + coll, material="SS304")
MB = [(x, s) for x in (-90, -30, 30, 90) for s in (-1, 1)]

result = asm.compound()

# ---------------------------------------------------------------- mechanism
Q = lambda p, kids: {k: p for k in kids}
RIG = {"crank_sprocket": "crankshaft", "flywheel": "crankshaft"}
RIG.update({f"flywheel_bolt_{i}": "crankshaft" for i in range(1, 7)})
for i in range(1, 5):
    RIG[f"wrist_pin_{i}"] = f"piston_{i}"
    RIG[f"ring_{i}_1"] = f"piston_{i}"; RIG[f"ring_{i}_2"] = f"piston_{i}"
RIG["cam_sprocket"] = "camshaft"
J = [{"name": "crank", "type": "revolute", "parent": "world", "child": "crankshaft", "axis": [1, 0, 0], "origin": [0, 0, 0], "range": [-3600, 3600]},
     {"name": "cam", "type": "belt", "parent": "world", "child": "camshaft", "axis": [1, 0, 0], "origin": [0, 0, ZC], "ratio": P["cam_to_crank_ratio"], "of": "crank"}]
LOOPS = []
for i in range(4):
    J.append({"name": f"rod_{i+1}", "type": "revolute", "parent": "crankshaft", "child": f"rod_{i+1}", "axis": [1, 0, 0], "origin": [XC[i], 0, ZP[i]], "range": [-3600, 3600]})
    J.append({"name": f"piston_{i+1}", "type": "prismatic", "parent": "world", "child": f"piston_{i+1}", "axis": [0, 0, 1], "origin": [XC[i], 0, ZS[i]], "range": [-200, 200]})
    LOOPS.append({"a": f"rod_{i+1}", "b": f"piston_{i+1}", "point": [XC[i], 0, ZS[i]]})
MECH = {"joints": J, "drive": {"joint": "crank"}, "rigid": RIG, "loops": LOOPS}
CASES = [{"joint": "crank", "range": [0, 360], "steps": 24}]
