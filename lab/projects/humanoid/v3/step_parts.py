"""Load export/humanoid_v3.step solids and match them to parts.json entries by (centre of mass, volume): concentric parts (barrel + motor) share a COM."""
import json
from pathlib import Path
import numpy as np
from build123d import import_step
from scipy.optimize import linear_sum_assignment
HERE = Path(__file__).resolve().parent
def load():
    sol = list(import_step(str(HERE / "export/humanoid_v3.step")).solids())
    pj = json.loads((HERE / "export/parts.json").read_text())
    C = np.array([[s.center().X, s.center().Y, s.center().Z] for s in sol]); V = np.array([abs(s.volume) for s in sol])
    Cp = np.array([p["com"] for p in pj]); Vp = np.array([p["vol"] for p in pj])
    cost = np.linalg.norm(C[:, None] - Cp[None], axis=2) + 1e-2 * np.abs(V[:, None] - Vp[None]) ** 0.5 + 1e-4 * np.abs(V[:, None] - Vp[None])
    r, c = linear_sum_assignment(cost)
    return {pj[j]["label"]: dict(shape=sol[i], link=pj[j]["link"], kind=pj[j]["kind"]) for i, j in zip(r, c)}
