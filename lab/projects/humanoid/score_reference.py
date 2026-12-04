#!/usr/bin/env python3
"""Rebuild and independently score the hand-authored humanoid arm baseline."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from oresme.calc.materials import get_material
from oresme.lab import pipeline
from oresme.lab.run_lowtier import load_task_file
from oresme.tools.cad import run_cad_script
from oresme.tools import robot as robot_tools

ROOT = Path(__file__).resolve().parent
TASK = REPO / "lab/tasks/humanoid-arm-motion-v1/task.json"
BUILD = ROOT / "build"


def main() -> int:
    task = load_task_file(TASK)
    result = run_cad_script((ROOT / "design.py").read_text(), BUILD,
                            density_g_cm3=get_material(task.spec.material).density_g_cm3)
    step = result.step_path
    # The reference robot mapping is independently maintained beside the
    # controller example. The scoring code derives mass/inertia from STEP.
    (BUILD / "robot.json").write_text((ROOT / "control/robot.json").read_text())
    robot_model = json.loads((ROOT / "control/robot.json").read_text())
    pose = robot_tools.analyze_pose(robot_model,
                                    {"id": task.spec.pose_cases[0].id,
                                     "joints": task.spec.pose_cases[0].joints,
                                     "payload_kg": task.spec.pose_cases[0].payload_kg,
                                     "reach_mm": task.spec.pose_cases[0].reach_mm,
                                     "extra": task.spec.pose_cases[0].extra}, step)
    card, advisories = pipeline._score_built("humanoid-arm-reference", step, task.spec, BUILD / "score")
    report = {"status": "PASS" if card.all_pass else "FAIL", "scorecard": card.__dict__, "advisories": advisories,
              "analysis_lines": pose["lines"],
              "scope": "hand-authored concept reference; calculated/simulated software checks only; no physical validation"}
    (BUILD / "reference_score.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if card.all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
