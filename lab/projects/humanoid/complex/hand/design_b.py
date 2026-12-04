# ---- part B of hand/design.py (exec'd in the same namespace): palm, thumb, wrist, forearm shell, servos/spools, MECH, tendon closed forms
# ------------------------------------------------------------------------------------------------ dims
Z_D = -17.6                      # wrist deviation axis (Y)
Z_F = Z_D - 46.0                 # wrist flexion axis (X)
RE_F, RN_F = 15.0, 11.0          # forearm tip half-height / carpus lug radius
RE_D, RN_D = 17.0, 12.0          # carpus half-width (rounds about Y) / palm lug radius
cdF = clevis_dims(36.0, d=5.0)
cdD = clevis_dims(30.0, d=5.0)
sF, sD = RE_F + 0.6, RE_D + 0.6
rhoF, rhoD = math.hypot(sF, RN_F), math.hypot(sD, RN_D)
DUCT_X = [-15.0, -11.5, -8.0, 8.0, 11.5, 15.0]            # tendon ducts across the wrist (pinky, ring, thumb-opp, middle, index, thumb-flex)
DUCT_FOR = ["pinky", "ring", "thumb_opp", "middle", "index", "thumb"]
DUCT_Y = -5.0                    # tendon ducts run close to the wrist axes (small wrist-flex path change)


def slot_cutter(fr, cd, rho):
    g, Rs, hx = cd["g"], rho + 0.3, cd["W"] / 2 + 1.0
    slot = cylx(Rs, -g / 2, g / 2).fuse(Pos(0, 0, Rs / 2 + 2) * Box(g, 2 * Rs, Rs + 4))
    return slot.moved(fr), cylx(cd["bore_r"], -hx + 1.0, hx - 1.0).moved(fr)


# ------------------------------------------------------------------------------------------------ palm
psec = [(0, 0, 0, 27, 14), (14, 0, 0, 34, 17.0), (40, 0.5, 0, 41, 16.6), (70, 0, 0, 42, 12.2), (ZP, 0, 0, 41, RE_PALM), (ZP + 22, 0, 0, 41, RE_PALM)]     # fleshy heel (thenar/hypothenar) swelling, tapering to the knuckle line
palm = loft_z(psec, 2.7, 44)
cells = {"index": (18, 70), "middle": (0, 18), "ring": (-18, 0), "pinky": (-70, -18)}
for k, sp in FING.items():
    c0, c1 = cells[k]
    zi = ZP + sp["dz"]
    cut = Pos((c0 + c1) / 2, 0, zi + 40) * Box(c1 - c0, 100, 80)
    cut = cut - cylx(RE_PALM, c0 - 1, c1 + 1, 0, zi)
    palm = palm - cut
# thumb boss on the palm (CMC fork)
O_C = np.array([51.5, -5.0, 40.0])
FZ0 = unit((0.5, -0.12, 0.86))
CAX = unit(np.cross(FZ0, unit((0.05, -0.9, 0.4))))
FXT = unit(np.array([0, -1.0, 0]) - np.dot([0, -1.0, 0], FZ0) * FZ0)
cdC = clevis_dims(26.0, d=3.6)
ReC = 11.0
FRc = FR(O_C, CAX, FZ0)
boss = (Pos(0, 0, -19) * Box(26, 2 * ReC, 38)).fuse(cylx(ReC, -13, 13))
boss = boss.fuse(Pos(0, 0, -24) * Box(30, 2 * ReC + 2, 20))
bk = Pos(0, 0, -150) * Box(30, 600, 300)
bk = bk.fuse(cylx(ReC, -15, 15))
boss = (boss.moved(FRc)) & bk.moved(FRc)
palm = palm.fuse(boss)
# palm arch (dished palmar surface) and dorsal lightening pockets
dish = loft_z([(5, 0, -17.5, 6, 2.5), (18, 0, -17.8, 18, 5.5), (40, 0, -16.5, 26, 6.2), (62, 0, -14.8, 22, 5.2), (80, 0, -13.0, 12, 2.5)], 2.2, 36)
palm = palm - dish
DISH_BIG = loft_z([(z_, x_, y_, a_ + 1.0, b_ + 2.4) for (z_, x_, y_, a_, b_) in [(5, 0, -17.5, 6, 2.5), (18, 0, -17.8, 18, 5.5), (40, 0, -16.5, 26, 6.2), (62, 0, -14.8, 22, 5.2), (80, 0, -13.0, 12, 2.5)]], 2.2, 36)
for xx in (-20, 0, 20):
    palm = palm - Pos(xx, 14.8, 20) * (Rot(X=90) * Cylinder(7.5, 12))
# finger forks in the palm
for k, sp in FING.items():
    Jf = FD[k]["J"][0]
    zi = ZP + sp["dz"]
    fr = Location((sp["x"], 0, zi))
    sl, bo = slot_cutter(fr, Jf["cd"], Jf["rho"])
    palm = palm - sl - bo
# CMC slot
Jc_tmp = joint_dims((22, 19, 17, 15, 12.5), 4, dict(cd=cdC, Re=ReC, extra=4.0))
sl, bo = slot_cutter(FRc, cdC, Jc_tmp[0]["rho"])
palm = palm - sl - bo
# wrist tab (palm lug about Y) and carpus tongue handled below
palm = palm.fuse(Rot(Z=0) * (tongue(None, RN_D, cdD, sD)).moved(FR((0, 0, Z_D), (0, 1, 0), (0, 0, 1))))
palm = palm - cylx(cdD["bore_r"], -cdD["tt"] / 2 - 1, cdD["tt"] / 2 - 1 + 2).moved(FR((0, 0, Z_D), (0, 1, 0), (0, 0, 1)))
# tendon ducts + elastic return channels in the palm
FALL = {}
for k, sp in FING.items():
    Jf = FD[k]["J"][0]
    zi = ZP + sp["dz"]
    Rs = Jf["rho"] + 0.3
    a_p = math.sqrt(Rs ** 2 - 6.5 ** 2)
    xw = DUCT_X[DUCT_FOR.index(k)]
    palm = palm - rod((xw, DUCT_Y, 0.0), (sp["x"], -6.5, zi - a_p + 1.5), 0.9, ext=1.5)
    palm = palm - rod((sp["x"], 6.5, zi - a_p + 1.5), (sp["x"], 6.5, zi - 44), 0.6, ext=0.5)
    palm = palm - (Pos(sp["x"], 11.0, zi - 44) * Box(5.0, 11.0, 6.0))
    FALL[k] = dict(a_pal=a_p, y_pal=-6.5, a_dor=a_p, y_dor=6.5)
palm = single(palm)

# ------------------------------------------------------------------------------------------------ thumb
TW = (22.0, 19.0, 17.0, 15.0, 12.5)
TL = (38.0, 28.0, 20.0, 22.0)
TH = build_chain(O_C, FZ0, [CAX, FXT, FXT, FXT], TW, TL, dict(cd=cdC, Re=ReC, extra=4.0))
TN = ["thumb_metacarpal", "thumb_proximal_phalanx", "thumb_middle_phalanx", "thumb_distal_phalanx"]
TJ = ["cmc", "mcp", "pip", "dip"]
for j in range(4):
    asm.add(TN[j], TH["seg"][j], material="PLA")
    asm.add(f"thumb_pin_{TJ[j]}", TH["pins"][j], material="Steel-4140")
asm.add("thumb_tip_pad", TH["pad"], material="TPU")
from build123d import Axis as _Ax
for _ang in (0.0, 7.5, 15.0, 22.5, 30.0, 37.5, 45.0, 52.5, 60.0):        # CMC opposition sweep: carve clearance notches where the metacarpal shoulders graze the boss
    _m = TH["seg"][0].rotate(_Ax((float(O_C[0]), float(O_C[1]), float(O_C[2])), tuple(float(x) for x in CAX)), _ang)
    _ov = palm & _m
    for _s in (list(_ov.solids()) if _ov else []):
        _bb = _s.bounding_box()
        palm = palm - (Pos((_bb.min.X + _bb.max.X) / 2, (_bb.min.Y + _bb.max.Y) / 2, (_bb.min.Z + _bb.max.Z) / 2) * Box(_bb.size.X + 3.0, _bb.size.Y + 3.0, _bb.size.Z + 3.0))
palm = single(palm)
# TPU palm pad: the 2.4 mm slab the dish used to leave bare is a separate soft part seated in a recess (outer surface unchanged)
_pp = palm & DISH_BIG
_pads = sorted(_pp.solids(), key=lambda s_: -s_.volume)
palm_pad = _pads[0]
palm = single(palm - DISH_BIG)
asm.add("palm", palm, material="PLA")
asm.add("palm_pad", palm_pad, material="TPU")


# ------------------------------------------------------------------------------------------------ wrist: carpus
carp = loft_z([(Z_F + sF - 0.4, 0, 0, 17.5, 15.0), (Z_F + 0.5 * (sF + 46) , 0, 0, 19.0, 15.2), (Z_D + 0.5 * RE_D, 0, 0, 17.2, 15.0), (Z_D + RE_D + 0.8, 0, 0, 17.0, 15.0)], 3.0, 40)
FRd = FR((0, 0, Z_D), (0, 1, 0), (0, 0, 1))
FRf = FR((0, 0, Z_F), (1, 0, 0), (0, 0, 1))
carp = carp.fuse(tongue(None, RN_F, cdF, sF).moved(FRf))
carp = fork_apply(carp, FRd, RE_D, cdD, rhoD)
carp = carp - cylx(cdF["bore_r"], -cdF["tt"] / 2 - 1, cdF["tt"] / 2 + 1).moved(FRf)
for xw in DUCT_X:
    carp = carp - rod((xw, DUCT_Y, Z_F + sF - 2), (xw, DUCT_Y, Z_D + RE_D + 2), 0.9, ext=1)
carp = single(carp)
asm.add("carpus", carp, material="PLA")
asm.add("wrist_pin_flex", pin_solid(FRf, cdF, length=cdF["W"] - 0.6), material="Steel-4140")
asm.add("wrist_pin_dev", pin_solid(FRd, cdD, length=cdD["W"] - 0.6), material="Steel-4140")

# ------------------------------------------------------------------------------------------------ forearm shell
zE = Z_F - 195.0
fsec = [(zE, 0, 0, 34, 29), (Z_F - 170, 0, 0, 34, 29), (Z_F - 130, 0, 0, 33, 28.2), (Z_F - 92, 0, 0, 31, 26.2), (Z_F - 55, 0, 0, 27, 22.6),
        (Z_F - 25, 0, 0, 21.5, 18.2), (Z_F, 0, 0, 18, RE_F), (Z_F + RE_F + 0.6, 0, 0, 18, RE_F)]     # monotonic taper (no bowling-pin belly): wide elbow cuff -> wrist
WALL = 2.4
fo = fsec[0]
osec = [(zE, 0, 0, fo[3] * 0.70, fo[4] * 0.70), (zE + 6.0, 0, 0, fo[3] * 0.92, fo[4] * 0.92), (zE + 14.0, 0, 0, fo[3] * 1.0, fo[4] * 1.0)] + fsec[1:]


def resample(secs, z0, z1, step):
    zs = np.array([q[0] for q in secs]); A_ = np.array([q[3] for q in secs]); B_ = np.array([q[4] for q in secs])
    n_ = max(2, int(round((z1 - z0) / step)) + 1)
    return [(float(z), 0.0, 0.0, float(np.interp(z, zs, A_)), float(np.interp(z, zs, B_))) for z in np.linspace(z0, z1, n_)]


osec = resample(osec, zE, Z_F + RE_F + 0.6, 17.0)
outer = O.loft(osec, "z", 2.6, 44)
cs_ = resample(osec, zE + WALL, Z_F - 26.0, 17.0)
cav = [(q[0], 0, 0, q[3] - WALL, q[4] - WALL) for q in cs_]
cavity = O.loft(cav, "z", 2.6, 44)
outer = fork_apply(outer, FRf, RE_F, cdF, rhoF, ear_extra=0.0, keep_hx=80.0)
shell = outer - cavity
shell = shell - cylz(7.0, zE - 5, zE + 24)          # harness / cable pass-through at the elbow end
for xw in DUCT_X:
    shell = shell - rod((xw, DUCT_Y, Z_F - 30), (xw, DUCT_Y, Z_F + RE_F + 2), 0.9, ext=1)
# servo bays: 3 rows x 2 columns, output shafts up (dorsal)
SV = dict(w=12.4, h=22.7, l=22.8, ear_l=32.5, ear_t=2.5, ear_y=16.0)
SROWS = [Z_F - 76, Z_F - 110, Z_F - 144]
SXS = [-14.0, 14.0]
Y_BOT = -14.0
SPOOL_R = 12.0                    # core radius: take-up = pi*R per 180 deg servo sweep
SPOOL_FL = 13.2                   # flange radius
def servo_solid(xs, zs):
    b = Pos(xs, Y_BOT + SV["h"] / 2, zs) * Box(SV["w"], SV["h"], SV["l"])
    ear = Pos(xs, Y_BOT + SV["ear_y"] + SV["ear_t"] / 2, zs) * Box(SV["w"], SV["ear_t"], SV["ear_l"])
    top = Y_BOT + SV["h"]
    boss1 = Pos(xs, top + 1.5, zs + 5.9) * (Rot(X=90) * Cylinder(5.5, 3.0))
    shaft = Pos(xs, top + 3.0 + 2.8, zs + 5.9) * (Rot(X=90) * Cylinder(2.45, 5.6))
    b = b.fuse(ear).fuse(boss1).fuse(shaft)
    b = try_fillet(b, lambda s: s.edges().filter_by(Axis.Y), 0.8)
    return single(b)
def spool_solid(xs, zs):
    top = Y_BOT + SV["h"]
    y0 = top + 3.2
    core = Pos(xs, y0 + 4.0, zs + 5.9) * (Rot(X=90) * Cylinder(SPOOL_R, 8.0))
    fl0 = Pos(xs, y0 + 0.75, zs + 5.9) * (Rot(X=90) * Cylinder(SPOOL_FL, 1.5))
    fl1 = Pos(xs, y0 + 7.25, zs + 5.9) * (Rot(X=90) * Cylinder(SPOOL_FL, 1.5))
    sp_ = core.fuse(fl0).fuse(fl1)
    sp_ = sp_ - (Pos(xs, y0 + 4.0, zs + 5.9) * (Rot(X=90) * Cylinder(2.65, 8.2)))
    sp_ = sp_ - (Pos(xs, y0 + 4.0, zs + 5.9 + 6.0) * (Rot(X=90) * Cylinder(0.9, 8.2)))      # tendon anchor hole in the core
    sp_ = sp_ - (Pos(xs, y0 + 4.0, zs + 5.9 + 9.0) * (Rot(X=90) * Cylinder(0.9, 8.2)))      # second (cross) hole for a locking knot
    return single(sp_)
SERVO_FOR = {}
cradles = None
SVN = []
for r_i, zr in enumerate(SROWS):
    for c_i, xs in enumerate(SXS):
        idx = r_i * 2 + c_i
        sv = servo_solid(xs, zr)
        # cradle: block from the inner skin up to the ear plate, pocketed for the servo (+0.25)
        cr = Pos(xs, (Y_BOT - 6.5 + Y_BOT + SV["ear_y"]) / 2, zr) * Box(SV["w"] + 7.0, SV["ear_y"] + 6.5, SV["ear_l"] + 7.0)
        pk = (Pos(xs, Y_BOT + SV["h"] / 2, zr) * Box(SV["w"] + 0.5, SV["h"] + 0.5, SV["l"] + 0.5)).fuse(Pos(xs, Y_BOT + SV["ear_y"] + SV["ear_t"] / 2, zr) * Box(SV["w"] + 0.5, SV["ear_t"] + 0.5, SV["ear_l"] + 0.5))
        cr = cr - pk
        cr = cr - (Pos(xs, Y_BOT + 4, zr + 5.9) * Box(14.0, 12, 8))   # clearance below under-chassis
        shell = shell.fuse(cr & outer)
        asm.add(f"servo_{idx + 1}", sv, material="PA12")
        asm.add(f"spool_{idx + 1}", spool_solid(xs, zr), material="PETG")
        SVN.append((f"servo_{idx + 1}", f"spool_{idx + 1}"))
WIN = []
for zr in SROWS:                      # dorsal service windows over each servo row: spools, servos and cable paths stay visible
    zc = zr + 5.9
    WIN.append(Pos(0, Y_BOT + SV["h"] + 1.0 + 30.0, zc) * Box(2 * (SXS[1] + SPOOL_FL + 2.0), 60.0, 2 * (SPOOL_FL + 1.5)))
for w_ in WIN:
    shell = shell - w_
big = 800
fa_pal = single(shell & (Pos(0, -big / 2, 0) * Box(big, big, 2 * big)))
fa_dor = single(shell & (Pos(0, big / 2, 0) * Box(big, big, 2 * big)))
asm.add("forearm_palmar", fa_pal, material="PLA")
asm.add("forearm_dorsal", fa_dor, material="PLA")

# ------------------------------------------------------------------------------------------------ closed-form tendon paths
def hinge_paths(res, w, L, a_pal0, y_pal0, a_dor0, y_dor0, p_scale=1.0):
    """Per hinge j: palmar chord params (a1,y1,a2,y2) and dorsal chord params. Hinge 0 uses the parent exits a_pal0/y_pal0."""
    out = []
    for j, b in enumerate(res["bars"]):
        yp = lambda z_, b=b: -(b["ps0"] + (b["ps1"] - b["ps0"]) * z_ / b["L"])
        yq = lambda z_, b=b: (b["qs0"] + (b["qs1"] - b["qs0"]) * z_ / b["L"])
        if j == 0:
            a1p, y1p, a1d, y1d = a_pal0, y_pal0, a_dor0, y_dor0
        else:
            pb = res["bars"][j - 1]
            ypp = lambda z_, pb=pb: -(pb["ps0"] + (pb["ps1"] - pb["ps0"]) * z_ / pb["L"])
            yqp = lambda z_, pb=pb: (pb["qs0"] + (pb["qs1"] - pb["qs0"]) * z_ / pb["L"])
            a1p, y1p = pb["L"] - pb["ze"], ypp(pb["ze"])
            a1d, y1d = pb["L"] - pb["ze2"], yqp(pb["ze2"])
        out.append(dict(pal=(a1p, y1p, b["zs"], yp(b["zs"])), dor=(a1d, y1d, b["zs"], yq(b["zs"]))))
    return out


TENDON = {}
_RJ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ranges.json")
RJ = json.load(open(_RJ)) if os.path.exists(_RJ) else {}
RANGES = {"mcp": 90.0, "pip": 100.0, "dip": 80.0}
GRASP = {"mcp": 52.0, "pip": 68.0, "dip": 42.0}
for k, sp in FING.items():
    hp = hinge_paths(FD[k], sp["w"], sp["L"], FALL[k]["a_pal"], FALL[k]["y_pal"], FALL[k]["a_dor"], FALL[k]["y_dor"])
    rows = []
    for j, h in enumerate(hp):
        th_full = RJ.get(f"{k}_{JN[j]}", (0, list(RANGES.values())[j]))[1]
        d_pal = chord(*h["pal"], th_full) - chord(*h["pal"], 0)
        d_dor = chord(*h["dor"], th_full) - chord(*h["dor"], 0)
        d_gr = chord(*h["pal"], list(GRASP.values())[j]) - chord(*h["pal"], 0)
        rows.append(dict(joint=JN[j], palmar_params=[round(x, 3) for x in h["pal"]], dL_palmar_full_mm=round(d_pal, 3), dL_elastic_full_mm=round(d_dor, 3),
                         dL_palmar_grasp_mm=round(d_gr, 3), eff_moment_arm_mm=round(d_pal / math.radians(th_full), 3),
                         curve=[[t, round(chord(*h["pal"], t) - chord(*h["pal"], 0), 3)] for t in range(0, int(th_full) + 1, 10)]))
    TENDON[k] = dict(joints=rows, dL_palmar_full_total_mm=round(sum(r["dL_palmar_full_mm"] for r in rows), 2),
                     dL_palmar_grasp_total_mm=round(sum(r["dL_palmar_grasp_mm"] for r in rows), 2),
                     dL_elastic_full_total_mm=round(sum(r["dL_elastic_full_mm"] for r in rows), 2))
# thumb: flexor passes cmc, mcp, pip, dip
Rs_c = Jc_tmp[0]["rho"] + 0.3
a_c = math.sqrt(Rs_c ** 2 - 8.0 ** 2)
hp = hinge_paths(TH, TW, TL, a_c, -8.0, a_c, 8.0)
rows = []
TRANGE = {"cmc": 60.0, "mcp": 60.0, "pip": 80.0, "dip": 70.0}
for j, h in enumerate(hp):
    th_full = RJ.get(f"thumb_{TJ[j]}", (0, TRANGE[TJ[j]]))[1]
    rows.append(dict(joint="thumb_" + TJ[j], dL_palmar_full_mm=round(chord(*h["pal"], th_full) - chord(*h["pal"], 0), 3),
                     dL_elastic_full_mm=round(chord(*h["dor"], th_full) - chord(*h["dor"], 0), 3), palmar_params=[round(x, 3) for x in h["pal"]],
                     curve=[[t, round(chord(*h["pal"], t) - chord(*h["pal"], 0), 3)] for t in range(0, int(th_full) + 1, 10)]))
TENDON["thumb"] = dict(joints=rows, dL_palmar_full_total_mm=round(sum(r["dL_palmar_full_mm"] for r in rows), 2))
# wrist coupling of every tendon (flexion about X at the carpus: ear exit -> carpus face)
def wrist_dl(th):
    a1, a2 = -math.sqrt(RE_F ** 2 - DUCT_Y ** 2), sF
    return chord(a1, DUCT_Y, a2, DUCT_Y, th) - chord(a1, DUCT_Y, a2, DUCT_Y, 0)
TENDON["wrist_flex_coupling_mm"] = {str(t): round(wrist_dl(t), 3) for t in (-30, 0, 30, 60)}
OUT["tendon"] = TENDON
OUT["spool_radius_mm"] = SPOOL_R
OUT["servo_travel_mm_180deg"] = round(math.pi * SPOOL_R, 1)
OUT["wrist_coupling_worst_mm"] = round(max(abs(wrist_dl(t)) for t in (-50, 60)), 2)       # chord model, likely pessimistic (real path wraps the boss); NOT covered by the spool margin
OUT["spool_margin"] = {k: round(math.pi * SPOOL_R / abs(TENDON[k]["dL_palmar_grasp_total_mm"]), 2) for k in FING}     # take-up / grasp need (power grip pose angles)
OUT["spool_margin_full_flex"] = {k: round(math.pi * SPOOL_R / abs(TENDON[k]["dL_palmar_full_total_mm"]), 2) for k in FING}

# ------------------------------------------------------------------------------------------------ MECH
result = asm.compound()
MECH_J, RIG = [], {}
def J_(name, parent, child, axis, origin, rng):
    rng = RJ.get(name, rng)
    MECH_J.append({"name": name, "type": "revolute", "parent": parent, "child": child, "axis": [float(x) for x in axis], "origin": [float(x) for x in origin], "range": list(rng)})
J_("wrist_flex", "forearm_palmar", "carpus", (1, 0, 0), (0, 0, Z_F), (-50, 60))
J_("wrist_dev", "carpus", "palm", (0, 1, 0), (0, 0, Z_D), (-25, 25))
RIG["palm_pad"] = "palm"; RIG["wrist_pin_flex"] = "carpus"; RIG["wrist_pin_dev"] = "palm"; RIG["forearm_dorsal"] = "forearm_palmar"
for sv, spl in SVN:
    RIG[sv] = "forearm_palmar"; RIG[spl] = "forearm_palmar"
for k in FING:
    chain = [f"{k}_{n}_phalanx" for n in NM]
    par = "palm"
    for j in range(3):
        J_(f"{k}_{JN[j]}", par, chain[j], (1, 0, 0), FD[k]["pts"][j], (0, list(RANGES.values())[j]))
        RIG[f"{k}_pin_{JN[j]}"] = chain[j]
        par = chain[j]
    RIG[f"{k}_tip_pad"] = chain[2]
par = "palm"
for j in range(4):
    J_(f"thumb_{TJ[j]}", par, TN[j], CAX if j == 0 else FXT, O_C if j == 0 else TH["pts"][j], (0, TRANGE[TJ[j]]))
    RIG[f"thumb_pin_{TJ[j]}"] = TN[j]
    par = TN[j]
RIG["thumb_tip_pad"] = TN[3]
MECH = {"joints": MECH_J, "drive": {"joint": "middle_mcp"}, "rigid": RIG}
OUT["joint_axes"] = {j["name"]: dict(axis=j["axis"], origin=j["origin"]) for j in MECH_J}
OUT["constants"] = dict(Z_D=Z_D, Z_F=Z_F, ZP=ZP, O_C=list(map(float, O_C)), FZ0=list(map(float, FZ0)), CAX=list(map(float, CAX)), FXT=list(map(float, FXT)),
                        SERVO_ROWS=SROWS, SERVO_X=SXS)
FIXED_MASS_G = {f"servo_{i}": 9.0 for i in range(1, 7)}
POSES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'poses.json'))) if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'poses.json')) else {}
