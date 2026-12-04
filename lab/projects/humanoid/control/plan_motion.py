#!/usr/bin/env python3
"""Plan a validated, synchronized joint-space trajectory from JSON to CSV and ROS 2 YAML."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

# Resolve the repository's existing motion planner without requiring installation.
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))
from oresme.tools import trajectory  # noqa: E402


def _finite(value, label):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{label} must be finite")
    return value


def load_and_plan(robot_path: Path, plan_path: Path, step_path: Path | None = None):
    robot, plan = json.loads(robot_path.read_text()), json.loads(plan_path.read_text())
    joints = [j for j in robot.get("joints", []) if j.get("type", "revolute") != "fixed"]
    if not joints or any(j.get("type", "revolute") != "revolute" for j in joints):
        raise ValueError("robot must declare at least one movable revolute joint; prismatic joints are not supported")
    names = [j["name"] for j in joints]
    if len(set(names)) != len(names):
        raise ValueError("robot joint names must be unique")
    waypoints = plan.get("waypoints")
    if not isinstance(waypoints, list) or len(waypoints) < 2:
        raise ValueError("plan needs at least two waypoints")
    rows = []
    for k, waypoint in enumerate(waypoints):
        q = waypoint.get("joints")
        if not isinstance(q, dict) or set(q) != set(names):
            raise ValueError(f"waypoint {k} must specify exactly these joints: {', '.join(names)}")
        vals = {n: _finite(q[n], f"waypoint {k} {n}") for n in names}
        for joint in joints:
            n = joint["name"]
            lo, hi = float(joint.get("lower", -180)), float(joint.get("upper", 180))
            if vals[n] < lo - 1e-9 or vals[n] > hi + 1e-9:
                raise ValueError(f"waypoint {k} {n}={vals[n]:g} deg outside robot limits [{lo:g}, {hi:g}]")
        rows.append(vals)

    limits = plan.get("limits", {})
    vmax = limits.get("velocity_deg_s", {})
    amax = limits.get("acceleration_deg_s2", {})
    jmax = limits.get("jerk_deg_s3", {})
    if set(vmax) != set(names) or set(amax) != set(names) or set(jmax) != set(names):
        raise ValueError("velocity, acceleration and jerk limits must each specify every movable joint exactly")
    vmax = {n: _finite(vmax[n], f"velocity {n}") for n in names}
    amax = {n: _finite(amax[n], f"acceleration {n}") for n in names}
    jmax = {n: _finite(jmax[n], f"jerk {n}") for n in names}
    for joint in joints:
        n = joint["name"]
        rated = float(joint.get("velocity", vmax[n]))
        if min(vmax[n], amax[n], jmax[n]) <= 0:
            raise ValueError(f"motion limits for {n} must be > 0")
        if vmax[n] > rated + 1e-9:
            raise ValueError(f"requested {n} velocity {vmax[n]:g} deg/s exceeds robot declaration {rated:g} deg/s")
    dt = _finite(plan.get("sample_period_s", 0.02), "sample_period_s")
    if dt <= 0 or dt > 0.1:
        raise ValueError("sample_period_s must be > 0 and <= 0.1 s")
    tr = trajectory.via(rows, vmax=vmax, amax=amax, jmax=jmax, mode="stop", profile="scurve", dt=dt, names=names)
    peaks = tr.peaks()
    for i, n in enumerate(names):
        if float(peaks["qd"][i]) > vmax[n] * (1 + 1e-6) or float(peaks["qdd"][i]) > amax[n] * (1 + 1e-5):
            raise ValueError(f"planned motion exceeds configured limits for {n}")
    collision = None
    if step_path is not None:
        step_path = step_path.resolve()
        if not step_path.is_file():
            raise ValueError(f"STEP assembly does not exist: {step_path}")
        checker = trajectory.robot_checker(robot, step_path, tol_mm3=float(plan.get("collision_tolerance_mm3", 0.5)))
        joint_limits = {j["name"]: (float(j.get("lower", -180)), float(j.get("upper", 180))) for j in joints}
        collision = trajectory.check_trajectory(checker, tr, joint_limits, float(plan.get("collision_step_deg", 2.0)))
        if collision["verdict"] != "clear":
            pair = collision.get("pair")
            pose = collision.get("first_pose")
            raise ValueError(f"trajectory collision check failed ({collision['verdict']}) at t={collision.get('t_s')} s; pair={pair}, pose={pose}")
    return joints, tr, {"velocity_deg_s": vmax, "acceleration_deg_s2": amax, "jerk_deg_s3": jmax, "peaks": peaks,
                        "collision_check": collision}


def write_outputs(joints, tr, limits, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    names = tr.names
    csv_path = out_dir / "joint_trajectory.csv"
    fields = ["time_s"]
    for n in names:
        fields.extend((f"{n}_position_deg", f"{n}_velocity_deg_s", f"{n}_acceleration_deg_s2"))
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for k, t in enumerate(tr.t):
            row = {"time_s": f"{t:.6f}"}
            for i, n in enumerate(names):
                row[f"{n}_position_deg"] = f"{tr.q[k, i]:.8f}"
                row[f"{n}_velocity_deg_s"] = f"{tr.qd[k, i]:.8f}"
                row[f"{n}_acceleration_deg_s2"] = f"{tr.qdd[k, i]:.8f}"
            writer.writerow(row)

    # ROS JointTrajectory uses SI angular units (radians, rad/s, rad/s²), unlike the input robot JSON (degrees).
    yaml_path = out_dir / "ros2_joint_trajectory.yaml"
    lines = ["joint_names:", *[f"  - {n}" for n in names], "points:"]
    for k, t in enumerate(tr.t):
        total_ns = int(round(float(t) * 1_000_000_000))
        sec, nanosec = divmod(total_ns, 1_000_000_000)
        positions = [math.radians(float(x)) for x in tr.q[k]]
        velocities = [math.radians(float(x)) for x in tr.qd[k]]
        accelerations = [math.radians(float(x)) for x in tr.qdd[k]]
        fmt = lambda xs: "[" + ", ".join(f"{x:.10g}" for x in xs) + "]"
        lines.extend((f"  - positions: {fmt(positions)}", f"    velocities: {fmt(velocities)}",
                      f"    accelerations: {fmt(accelerations)}", f"    time_from_start: {{sec: {sec}, nanosec: {nanosec}}}"))
    yaml_path.write_text("\n".join(lines) + "\n")

    summary = {
        "profile": "jerk-limited S-curve, stop at every waypoint",
        "samples": int(len(tr.t)), "duration_s": float(tr.t[-1]), "joint_order": names,
        "sample_period_s_nominal": float(tr.t[1] - tr.t[0]) if len(tr.t) > 1 else 0.0,
        "max_velocity_deg_s": {n: float(limits["peaks"]["qd"][i]) for i, n in enumerate(names)},
        "max_acceleration_deg_s2": {n: float(limits["peaks"]["qdd"][i]) for i, n in enumerate(names)},
        "outputs": [csv_path.name, yaml_path.name],
        "collision_check": (limits.get("collision_check") or {"verdict": "not_run", "reason": "no --step supplied"}),
        "note": "Trajectory is an offline command reference. Collision checking is only the sampled rigid-CAD path check when --step is supplied; no feedback, watchdog, torque/current limit, or hardware validation is included.",
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return csv_path, yaml_path, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--robot", type=Path, required=True, help="Oresme robot.json kinematic model")
    ap.add_argument("--plan", type=Path, required=True, help="motion plan JSON")
    ap.add_argument("--step", type=Path, help="neutral-pose CAD assembly; when supplied, reject swept collisions before writing commands")
    ap.add_argument("--out", type=Path, default=Path("motion_output"), help="output directory")
    args = ap.parse_args(argv)
    try:
        joints, tr, limits = load_and_plan(args.robot, args.plan, args.step)
        csv_path, yaml_path, summary = write_outputs(joints, tr, limits, args.out)
    except (ValueError, KeyError, json.JSONDecodeError) as e:
        ap.error(str(e))
    print(f"Planned {summary['samples']} samples over {summary['duration_s']:.3f} s")
    print(f"CSV: {csv_path}\nROS 2 JointTrajectory YAML: {yaml_path}")


if __name__ == "__main__":
    main()
