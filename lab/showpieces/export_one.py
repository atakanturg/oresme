import sys, json
from pathlib import Path
from oresme.export import export_project
d = Path(__file__).parent / sys.argv[1]
r = export_project(d)
bad = {k: v for k, v in r["files"].items() if not isinstance(v, str)}
print("exported", len(r["files"]), "files; failures:", bad)
