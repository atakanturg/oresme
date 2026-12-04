"""Real-model phrasing comparison: the same target project asked in different phrasings, harness arm, scored with the vague-prompt outcome scorer.
Variants come from `lab/phrasing_experiment.py --variants-json`. One result file per (target, variant): safe to run targets in parallel."""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import author_vague_prompts as V

ap = argparse.ArgumentParser()
ap.add_argument("--variants", required=True); ap.add_argument("--target", required=True)
ap.add_argument("--names", default="terse,impressive,spec-heavy,coach-refined"); ap.add_argument("--out", required=True)
ap.add_argument("--provider", default="codex"); ap.add_argument("--max-steps", type=int, default=25)
a = ap.parse_args()
from oresme.providers import get_provider
prov = get_provider(a.provider)
out = Path(a.out); (out / "results").mkdir(parents=True, exist_ok=True)
vs = json.loads(Path(a.variants).read_text())[a.target]
for name in a.names.split(","):
    rid = f"{a.target}__{name}"
    f = out / "results" / f"{rid}.json"
    if f.exists():
        continue
    prompt = vs[name]
    row = {"id": rid, "prompt": prompt, "harness": V.run_arm("harness", prompt, prov, out / rid, a.max_steps, "mechanical" if not a.target.endswith("elec") else "electronics")}
    f.write_text(json.dumps(row, indent=2))
    h = row["harness"]
    print(rid, h.get("delivered", h.get("error")), json.dumps(h.get("outcome", {}))[:300], flush=True)
