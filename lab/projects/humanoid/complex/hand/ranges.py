"""Find, per joint, the largest flexion (<= nominal range) at which the rigid assembly stays free of new interference (> 0.5 mm3) -> ranges.json
(mechanical stops from geometry).  Uses the OCC-boolean pair test of check.py on bbox-overlapping pairs.  python hand/ranges.py"""
import itertools, json, runpy, sys
from pathlib import Path
from oresme.tools import assembly as A, mechanism as MC
d = Path(__file__).parent
import shutil
if (d / "ranges.json").exists():
    shutil.copy(d / "ranges.json", d / "ranges_prev.json")
(d / "ranges.json").unlink(missing_ok=True)
ns = runpy.run_path(str(d / "design.py"), init_globals={"P": {}, "A": A})
kids = list(ns["result"].children); names = [k.label for k in kids]
M = MC.validate_mech(ns["MECH"], names)
links = {n: list(k.solids()) for n, k in zip(names, kids)}


def bad_pairs(q, tol=0.5):
    T = MC.poses(M, q)
    moved = {l: [s.moved(MC._loc(T[MC.link_of(M, l)])) for s in ss] for l, ss in links.items()}
    bb = {l: moved[l][0].bounding_box() for l in moved}
    out = set()
    for a, b in itertools.combinations(sorted(moved), 2):
        if MC.link_of(M, a) == MC.link_of(M, b):
            continue
        A_, B_ = bb[a], bb[b]
        if A_.max.X < B_.min.X or B_.max.X < A_.min.X or A_.max.Y < B_.min.Y or B_.max.Y < A_.min.Y or A_.max.Z < B_.min.Z or B_.max.Z < A_.min.Z:
            continue
        try:
            r = moved[a][0].intersect(moved[b][0])
            v = 0.0 if r is None else float(sum(x.volume for x in r.solids()))
        except Exception:
            v = 1e9
        if v > tol:
            out.add((a, b))
    return out


rest = bad_pairs({})
print("rest pairs:", rest)
res = json.loads((d / "ranges_prev.json").read_text()) if (d / "ranges_prev.json").exists() else {}
ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
for j in M["joints"]:
    if ONLY and not j["name"].startswith(ONLY):
        res.setdefault(j["name"], j["range"]); continue
    lo, hi = j["range"]
    n = j["name"]
    if n.startswith("wrist"):
        res[n] = [lo, hi]; continue
    ok = 0.0
    for v in range(5, int(hi) + 1, 5):
        if bad_pairs({n: float(v)}) - rest:
            break
        ok = float(v)
    for v in (ok + 1, ok + 2, ok + 3, ok + 4):
        if v >= hi or bad_pairs({n: v}) - rest:
            break
        ok = v
    res[n] = [0.0, min(ok, hi)]
    print(n, res[n], flush=True)
(d / "ranges.json").write_text(json.dumps(res, indent=1))
