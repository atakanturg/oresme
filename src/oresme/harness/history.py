from __future__ import annotations

import json
import time
from pathlib import Path


def installed_spec(project: Path) -> dict:
    """Read the spec for the installed revision, with a fallback for older projects and standalone runs."""
    project = Path(project)
    meta = project / ".oresme"
    state = meta / "state.json"
    try:
        runs = json.loads(state.read_text()).get("runs") or []
    except (FileNotFoundError, ValueError, AttributeError):
        runs = []
    directory = runs[-1].get("directory") if runs else None
    if directory and Path(directory).name == directory:
        paths = [meta / "runs" / directory / ".oresme" / "history.jsonl"]
    else:
        if runs:
            # Legacy projects used timestamp-only run directories and saved state after installing.
            saved_at = state.stat().st_mtime_ns
            histories = meta.glob("runs/????????-??????/.oresme/history.jsonl")
            paths = sorted(path for path in histories if path.stat().st_mtime_ns <= saved_at)
        else:
            paths = sorted(meta.glob("runs/*/.oresme/history.jsonl"))
        paths.append(meta / "history.jsonl")
    for path in reversed(paths):
        if path.is_file():
            for line in reversed(path.read_text().splitlines()):
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get("kind") == "spec":
                    return entry
    return {}


class ProjectHistory:
    """Append-only JSONL log of decisions, assumptions and validation results under .oresme/."""

    def __init__(self, project_dir: Path):
        self.path = Path(project_dir) / ".oresme" / "history.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, kind: str, **data) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, **data}) + "\n")

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l]
