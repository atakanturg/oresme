"""Build + animate the library mechanisms as CAD (build123d scripts -> STEP + mech.json -> motion.gif via _motion_anim).
    python -m oresme.tools.mech_demos OUT_DIR [name ...]      (default: all)
Each demo also records the closed-form quantity it should reproduce, checked in tests/test_mech_demos.py."""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

from . import mech_library as ml

HEAD = '''from build123d import *
import math
def bar(p, q, w=6.0, t=3.0, z=0.0):
    L = math.hypot(q[0]-p[0], q[1]-p[1]); a = math.degrees(math.atan2(q[1]-p[1], q[0]-p[0]))
    b = Pos((p[0]+q[0])/2, (p[1]+q[1])/2, z) * Rot(0, 0, a) * Box(L, w, t)
    for e in (p, q):
        b = b + Pos(e[0], e[1], z) * Cylinder(w/2, t)
    return b
def link(pts, w=6.0, t=3.0, z=0.0, closed=False):
    b = None
    segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed else [])
    for p, q in segs:
        s = bar(p, q, w, t, z)
        b = s if b is None else b + s
    return b
def post(p, r=4.0, h=14.0, z=-4.0):
    return Pos(p[0], p[1], z + h/2) * Cylinder(r, h)
def gear(z_teeth, r, t, x=0.0, y=0.0, zc=0.0, tooth=3.0):
    g = Cylinder(r - tooth/2, t)
    for k in range(z_teeth):
        g = g + Rot(0, 0, 360.0*k/z_teeth) * (Pos(r - tooth/4, 0, 0) * Box(tooth, max(1.5, 2*math.pi*r/z_teeth*0.45), t))
    return Pos(x, y, zc) * g
'''


def _mk(name, body, mech, lo, hi, extra=None):
    return {"name": name, "script": HEAD + body, "lo": lo, "hi": hi, "mech": mech, **(extra or {})}


def demo_cam():
    h, Rb, rr, e = 16.0, 28.0, 5.0, 0.0
    P, C = ml.cam_profile(h, Rb, rr, e, motion="cycloidal", n=240)
    pts = [(round(float(x), 3), round(float(y), 3)) for x, y in C]
    s0 = math.sqrt((Rb + rr) ** 2 - e ** 2)
    body = f'''pts = {pts}
cam = Pos(0, 0, 0) * extrude(Polygon(*pts, align=None), 8)
cam = cam + Cylinder(4, 8)
cam.label = "cam"
foll = Pos({e}, {s0 + 22}, 4) * Box(8, 44, 6) + Pos({e}, {s0}, 4) * Cylinder({rr}, 8)
foll.label = "follower"
guide = Pos(-6, {s0 + 30}, 4) * Box(3, 30, 10) + Pos(6, {s0 + 30}, 4) * Box(3, 30, 10)
guide.label = "frame"
result = Compound(children=[cam, foll, guide])
'''
    mech = {"joints": [{"name": "cam", "type": "revolute", "parent": "world", "child": "cam", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [0, 360]},
                       {"name": "follower", "type": "coupled", "parent": "world", "child": "follower", "axis": [0, 1, 0], "origin": [0, 0, 0],
                        "law": {"kind": "cam", "of": "cam", "lift": h, "motion": "cycloidal"}}], "drive": {"joint": "cam"}}
    return _mk("cam_follower", body, mech, 0, 360, {"cam": dict(lift=h, base_radius_mm=Rb, roller_radius_mm=rr, offset_mm=e)})


def demo_rack():
    r = 12.0
    body = f'''pin = gear(12, {r}, 8, 0, 0, 4); pin = pin + Pos(0, 0, 4) * Box({r*0.9}, 3, 9)
pin.label = "pinion"
rack = Pos(0, {-r - 5}, 4) * Box(150, 8, 8) + Pos(0, {-r - 5 + 4.5}, 4) * Box(150, 2, 8)
rack.label = "rack"
base = Pos(0, 0, -3) * Cylinder(3, 6) + Pos(0, {-r - 14}, 0) * Box(160, 4, 4)
base.label = "frame"
result = Compound(children=[pin, rack, base])
'''
    mech = {"joints": [{"name": "pinion", "type": "revolute", "parent": "world", "child": "pinion", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-360, 360]},
                       {"name": "rack", "type": "rack", "parent": "world", "child": "rack", "axis": [1, 0, 0], "origin": [0, -r - 5, 4], "pitch_radius_mm": r, "of": "pinion"}], "drive": {"joint": "pinion"}}
    return _mk("rack_pinion", body, mech, -180, 180)


def demo_belt():
    R1, R2, C = 14.0, 28.0, 80.0
    body = f'''p1 = Cylinder({R1}, 8) - Pos({R1*0.55}, 0, 0) * Cylinder(3, 9) - Pos(-{R1*0.55}, 0, 0) * Cylinder(3, 9)
p1 = Pos(0, 0, 4) * p1; p1.label = "driver"
p2 = Cylinder({R2}, 8) - Pos({R2*0.55}, 0, 0) * Cylinder(5, 9) - Pos(-{R2*0.55}, 0, 0) * Cylinder(5, 9) - Pos(0, {R2*0.55}, 0) * Cylinder(5, 9) - Pos(0, -{R2*0.55}, 0) * Cylinder(5, 9)
p2 = Pos({C}, 0, 4) * p2; p2.label = "driven"
belt = Pos(0, {R1 + 1}, 1) * Box({C}, 2, 2) + Pos(0, {-R1 - 1}, 1) * Box({C}, 2, 2)
belt.label = "frame"
result = Compound(children=[p1, p2, belt])
'''
    mech = {"joints": [{"name": "driver", "type": "revolute", "parent": "world", "child": "driver", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-720, 720]},
                       {"name": "driven", "type": "belt", "parent": "world", "child": "driven", "axis": [0, 0, 1], "origin": [C, 0, 0], "ratio": R1 / R2, "of": "driver"}], "drive": {"joint": "driver"}}
    return _mk("belt_drive", body, mech, 0, 360)


def demo_geneva(n=6):
    a = 50.0
    r = a * math.sin(math.pi / n)
    R = a * math.cos(math.pi / n)
    slots = " ".join(f"- Rot(0, 0, {360.0 * k / n}) * Pos({(a - r) + (R + 6 - (a - r)) / 2}, 0, 0) * Box({R + 6 - (a - r)}, 6.4, 10)" for k in range(n))
    body = f'''crank = link([(0, 0), ({r}, 0)], 8, 6, 3) + Pos({r}, 0, 7) * Cylinder(2.8, 8) + Pos(0, 0, 3) * Cylinder(({a} - {R}) + 4, 6)
crank.label = "driver"
wheel = Cylinder({R}, 6) {slots}
wheel = Pos({a}, 0, 3) * (Rot(0, 0, 180) * wheel)
wheel.label = "wheel"
base = post((0, 0), 3, 12) + post(({a}, 0), 3, 12)
base.label = "frame"
result = Compound(children=[crank, wheel, base])
'''
    mech = {"joints": [{"name": "driver", "type": "revolute", "parent": "world", "child": "driver", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-720, 720]},
                       {"name": "wheel", "type": "coupled", "parent": "world", "child": "wheel", "axis": [0, 0, -1], "origin": [a, 0, 0],
                        "law": {"kind": "geneva", "n": n, "of": "driver"}}], "drive": {"joint": "driver"}}
    # driver angle 0 = roller on the line of centres nearest the wheel: place the pin on the +x side of the driver at neutral
    return _mk("geneva_drive", body, mech, -180, 540, {"n": n})


def demo_scotch(e=14.0):
    body = f'''crank = Pos(0, 0, 3) * (Cylinder(20, 4) + Pos(0, {e}, 4) * Cylinder(3, 6))
crank.label = "crank"
yoke = Pos(0, 0, 7) * (Box(10, 70, 5) - Box(5.2, 64, 6)) + Pos(60, 0, 7) * Box(110, 8, 5)
yoke.label = "yoke"
base = Pos(0, 0, -2) * Cylinder(4, 8) + Pos(40, 30, -2) * Box(130, 4, 6) + Pos(40, -30, -2) * Box(130, 4, 6)
base.label = "frame"
result = Compound(children=[crank, yoke, base])
'''
    mech = {"joints": [{"name": "crank", "type": "revolute", "parent": "world", "child": "crank", "axis": [0, 0, -1], "origin": [0, 0, 0], "range": [0, 360]},
                       {"name": "yoke", "type": "coupled", "parent": "world", "child": "yoke", "axis": [1, 0, 0], "origin": [0, 0, 0], "law": {"kind": "scotch", "crank_mm": e, "of": "crank"}}],
            "drive": {"joint": "crank"}}
    return _mk("scotch_yoke", body, mech, 0, 360, {"e": e})


def _linkage_body(pins, links, grounds):
    """links: {label: ([points], z)} drawn as polylines (closed triangles for ternary links)."""
    s = ""
    for lab, (pts, z, closed) in links.items():
        s += f"{lab} = link({[(round(float(a), 3), round(float(b), 3)) for a, b in pts]}, 5, 2.5, {z}, {closed})\n{lab}.label = '{lab}'\n"
    s += "frame = " + " + ".join(f"post({(round(float(p[0]), 3), round(float(p[1]), 3))}, 3.5, 12)" for p in grounds) + "\nframe.label = 'frame'\n"
    s += "result = Compound(children=[" + ", ".join(list(links) + ["frame"]) + "])\n"
    return s


def demo_sixbar(kind="watt", theta0=20.0):
    p = ml.SIX_BAR_DEFAULT
    mech, s0 = ml.six_bar_mech(kind, theta0=theta0)
    O2, O4, O6 = (np.array(p[k]) for k in ("O2", "O4", "O6"))
    piv = s0["F"] if kind == "watt" else s0["E"]
    links = {"crank": ([O2, s0["A"]], 0, False), "coupler": ([s0["A"], s0["B"], s0["E"]], 3, True), "rocker": ([O4, s0["B"], s0["F"]], 0, True),
             "link5": ([piv, s0["G"]], 6, False), "link6": ([O6, s0["G"]], 3, False)}
    body = _linkage_body(None, links, [O2, O4, O6])
    # usable crank range: contiguous closure around the neutral angle
    lo = hi = 0.0
    while ml.six_bar_solve(kind, theta0 + hi + 1, p) is not None and hi < 60:
        hi += 1
    while ml.six_bar_solve(kind, theta0 + lo - 1, p) is not None and lo > -60:
        lo -= 1
    mech["joints"][0]["range"] = [lo, hi]
    return _mk(f"{kind}_sixbar", body, mech, lo, hi)


def demo_peaucellier(l=100.0, s=40.0, d=50.0, theta0=60.0):
    mech, pts = ml.peaucellier_mech(l, s, d, d, theta0)
    O, A = np.zeros(2), np.array([d, 0.0])
    Q, B, D, P = (pts[k] for k in "QBDP")
    links = {"crank": ([A, Q], 0, False), "OB": ([O, B], 3, False), "OD": ([O, D], 6, False), "QB": ([Q, B], 9, False), "QD": ([Q, D], 12, False),
             "BP": ([B, P], 15, False), "DP": ([D, P], 18, False)}
    body = _linkage_body(None, links, [O, A])
    mech["joints"][0]["range"] = [-30, 30]
    return _mk("peaucellier", body, mech, -28, 28)


def demo_planetary(Zs=24, Zr=72, m=1.5):
    Zp = (Zr - Zs) // 2
    rs, rp, rr = m * Zs / 2, m * Zp / 2, m * Zr / 2
    c = rs + rp
    body = f'''sun = gear({Zs}, {rs}, 8, 0, 0, 4)
sun.label = "sun"
planet = gear({Zp}, {rp}, 8, {c}, 0, 4) + Pos({c}, 0, 4) * Box(3, {rp * 1.2}, 9)
planet.label = "planet"
carrier = link([(0, 0), ({c}, 0)], 6, 3, 9) + Pos(0, 0, 9) * Cylinder(4, 3)
carrier.label = "carrier"
ring = Pos(0, 0, 4) * (Cylinder({rr + 5}, 8) - Cylinder({rr}, 9))
ring.label = "ring"
result = Compound(children=[sun, planet, carrier, ring])
'''
    mech = {"joints": [{"name": "sun", "type": "revolute", "parent": "world", "child": "sun", "axis": [0, 0, 1], "origin": [0, 0, 0], "range": [-720, 720]},
                       {"name": "carrier", "type": "belt", "parent": "world", "child": "carrier", "axis": [0, 0, 1], "origin": [0, 0, 0], "ratio": Zs / (Zs + Zr), "of": "sun"},
                       {"name": "planet", "type": "coupled", "parent": "carrier", "child": "planet", "axis": [0, 0, 1], "origin": [c, 0, 0],
                        "law": {"kind": "linear", "terms": {"sun": -Zs / Zp, "carrier": Zs / Zp}}}], "drive": {"joint": "sun"}}
    return _mk("planetary_gear", body, mech, 0, 360, {"Zs": Zs, "Zr": Zr})


DEMOS = {"cam_follower": demo_cam, "rack_pinion": demo_rack, "belt_drive": demo_belt, "geneva_drive": demo_geneva, "scotch_yoke": demo_scotch,
         "watt_sixbar": lambda: demo_sixbar("watt"), "stephenson_sixbar": lambda: demo_sixbar("stephenson"), "peaucellier": demo_peaucellier, "planetary_gear": demo_planetary}


def build(name, out_dir, gif=True, frames=36):
    """Write out_dir/<name>/{design.py, design.step, mech.json, motion.gif, motion_strip.png}; returns dict(step, mech, gif, labels, demo)."""
    from .cad import run_cad_script
    from . import mechanism as mc
    d = DEMOS[name]()
    out = Path(out_dir) / name
    out.mkdir(parents=True, exist_ok=True)
    res = run_cad_script(d["script"], out, 1.24)
    labels = list(mc.load_links(res.step_path))
    mech = mc.validate_mech(d["mech"], labels)
    (out / "mech.json").write_text(json.dumps(d["mech"], indent=1))
    info = {"step": str(res.step_path), "mech": mech, "labels": labels, "demo": d, "dir": str(out)}
    if gif:
        anim = Path(__file__).with_name("_motion_anim.py")
        p = subprocess.run([sys.executable, str(anim), str(res.step_path), str(out / "mech.json"), str(out / "motion.gif"), str(d["lo"]), str(d["hi"]), str(frames)],
                           capture_output=True, text=True, timeout=600)
        info["gif"] = str(out / "motion.gif") if (out / "motion.gif").exists() else None
        info["gif_error"] = None if info["gif"] else (p.stderr or p.stdout)[-400:]
    return info


if __name__ == "__main__":
    out = sys.argv[1]
    for n in (sys.argv[2:] or list(DEMOS)):
        r = build(n, out)
        print(n, r.get("gif"), r.get("gif_error") or "")
