"""True gear-mesh sweep (the rigid-body MECH cannot spin planets on a rotating carrier): sun theta, carrier theta/4, planets -theta/2.
python lab/showpieces/planetary_gearbox/sweep.py"""
import json, math, runpy, sys
from pathlib import Path
from build123d import Axis, Location, Pos
from oresme.tools import assembly as A
d = Path(__file__).parent
P = json.loads((d / "params.json").read_text())
ns = runpy.run_path(str(d / "design.py"), init_globals={"P": P, "A": A})
K = {c.label: c for c in ns["result"].children}
RATIO = ns["RATIO"]; RC = ns["RC"]
ZS = Axis((0, 0, 0), (0, 0, 1))
def vol(a, b):
    r = a.intersect(b)
    return 0.0 if r is None else (float(r.volume) if hasattr(r,'volume') else float(sum(x.volume for x in r)))
print("ratio", RATIO, "carrier/sun speed", 1 / RATIO, "planet/sun speed", -(1 - 1 / RATIO) * ns["zs"] / ns["zp"] + 1 / RATIO)
worst = 0
for th in [0, 5, 10, 20, 35, 60, 90, 180]:
    sun = K["sun_gear"].rotate(ZS, th)
    row = [th]
    for i in (1, 2, 3):
        p = K[f"planet_{i}"]
        cx, cy = RC * math.cos(math.radians(120 * (i - 1))), RC * math.sin(math.radians(120 * (i - 1)))
        p = p.rotate(Axis((cx, cy, 0), (0, 0, 1)), -th / 2 - th / RATIO)   # spin about own axis, then orbit with the carrier: absolute rotation = -th/2
        p = p.rotate(ZS, th / RATIO)
        # absolute spin = -th/2 : spin about own axis by (-th/2 - th/4) relative, then orbit by th/4 (rotation of whole body about z adds th/4)
        row += [round(vol(sun, p), 3), round(vol(K["ring_gear"], p), 3)]
        worst = max(worst, row[-1], row[-2])
    print("theta", row)
bad = K["planet_1"].rotate(Axis((RC, 0, 0), (0, 0, 1)), 10)
print("negative control (planet mis-clocked 10deg): sun overlap", round(vol(K["sun_gear"], bad), 3), "ring overlap", round(vol(K["ring_gear"], bad), 3))
print("max overlap mm3", worst)
