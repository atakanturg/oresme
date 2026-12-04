#!/bin/sh
# usage: review.sh [render]  (NOTRIM=1 for a fast proportion loop)
cd "$(dirname "$0")/../../../.."
.venv/bin/python lab/projects/humanoid/v3/build_v3.py 2>&1 | grep -v "^shell\|^trim" | tail -5
.venv/bin/python -m oresme.tools.visual_review lab/projects/humanoid/v3/export/humanoid_v3.step ${1:+lab/projects/humanoid/v3/review} 2>&1 | .venv/bin/python -c "
import sys,json
t=sys.stdin.read()
try: d=json.loads(t[t.index('{'):])
except Exception: print(t[-1500:]); raise SystemExit
print({k:d[k] for k in d if k not in('findings','metrics','scope')})
for f in d['findings']:
    if f['severity']!='ok': print(f['severity'],f['id'],f.get('value'),f.get('expected'),f.get('dev'))
"
