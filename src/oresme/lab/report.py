from __future__ import annotations

from pathlib import Path

from .registry import Registry


def render(lab: Path) -> str:
    reg = Registry(lab / "runs" / "registry.jsonl")
    ok, msg = reg.verify()
    recs = reg.records()
    builds = {r["run_id"]: r for r in recs if r["kind"] == "build"}
    lines = [f"# Oresme lab report", f"Registry integrity: {'OK' if ok else 'BROKEN - ' + msg} ({len(recs)} records)\n",
             "| task | model | isolated | contaminated | verdict | built vs reference (blunt) |", "|---|---|---|---|---|---|"]
    for r in recs:
        if r["kind"] != "compare":
            continue
        b = builds.get(r["run_id"], {})
        cells = []
        for k, m in r["comparison"]["metrics"].items():
            cells.append(f"{k} {m['built']:.4g}/{m['reference']:.4g} ({m['winner']})")
        lines.append(f"| {r['task']} | {b.get('model') or b.get('provider')} | {b.get('isolated')} | {b.get('contaminated')} | "
                     f"{r['comparison']['verdict']} | {'; '.join(cells) or '-'} |")
    return "\n".join(lines)
