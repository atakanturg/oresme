#!/usr/bin/env python3
"""Refresh the project's ROS/neutral CAD exports from the current robot model."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from oresme.export import export_project

ROOT = Path(__file__).resolve().parent


def main() -> int:
    # The controller folder owns the exact joint model consumed by the planner.
    # Copy it into the ordinary project root so Oresme's exporter and other CAD
    # tools see one self-contained project directory.
    shutil.copy2(ROOT / "control/robot.json", ROOT / "robot.json")
    result = export_project(ROOT, ROOT / "export")
    failed = {name: data.get("error") for name, data in result["files"].items() if isinstance(data, dict)}
    print(f"Project exports: {result['dir']}")
    print(f"Robot outputs: {', '.join(n for n in ('robot.urdf', 'robot.sdf') if (ROOT / 'export' / n).exists())}")
    if failed:
        print("Other format failures:")
        for name, error in failed.items():
            print(f"  {name}: {error}")
    return 0 if (ROOT / "export/robot.urdf").exists() and (ROOT / "export/robot.sdf").exists() else 1


if __name__ == "__main__":
    raise SystemExit(main())
