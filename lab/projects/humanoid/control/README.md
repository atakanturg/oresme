# Programmable joint motion example

`plan_motion.py` turns an ordered joint-space waypoint file into a synchronized, jerk-limited S-curve trajectory. It reuses Oresme's existing `trajectory.via()` implementation and writes both a CSV for inspection/logging and a ROS 2 `trajectory_msgs/msg/JointTrajectory` YAML message. No ROS installation or runtime import is needed to generate those artifacts.

## Run

From the repository root:

```sh
.venv/bin/python lab/projects/humanoid/control/plan_motion.py \
  --robot lab/projects/humanoid/control/robot.json \
  --plan lab/projects/humanoid/control/motion.json \
  --step lab/projects/humanoid/build/design.step \
  --out lab/projects/humanoid/control/output
```

The checked-in `robot.json` is a nominal kinematic example using assumed link masses and declared planning limits. Replace it with a robot description whose inertias, torque ratings, joint calibration, and physical limits have been measured or sourced before use on hardware.

## Input and output contract

- Input positions, speeds, accelerations, and jerk are degrees, degrees/s, degrees/s², and degrees/s³. Waypoints must provide exactly one value for every movable revolute joint.
- Position values are rejected if they exceed the joint's declared `lower` and `upper` bounds. Requested speed must not exceed the robot description's `velocity`; acceleration and jerk must be positive and are controlled by the plan.
- With `--step`, the planner samples every trajectory segment against the CAD solids using the robot kinematics and rejects detected geometric interference before it writes CSV or ROS 2 output. `motion.json` may set `collision_tolerance_mm3` and `collision_step_deg`; defaults are 0.5 mm³ and 2°.
- Every waypoint is a full stop. The existing synchronized S-curve planner makes all moving joints reach a waypoint together; this is not a blending or Cartesian-space planner. Each interval starts and ends with zero velocity and acceleration.
- CSV retains degrees. The ROS 2 YAML converts revolute positions, velocities, and accelerations to radians, radians/s, and radians/s² as required by ROS joint trajectory interfaces. Times are seconds.
- Samples are generated at a nominal 20 ms interval (the final endpoint is included; numerical sampling may not land exactly on every nominal interval).

## Safety boundary

This is an offline command-reference generator, not a robot controller. The optional CAD check samples a rigid-link path; it does not account for unsampled contacts, actuator housings that are not mapped solids, deformation, tolerances, cable routing, sensor feedback, current/torque watchdogs, communications, emergency stops, or real-time scheduling. It does not prove that the robot can produce the motion. Do not execute generated commands on hardware without checking actuator duty and thermal limits, encoder calibration, joint soft/hard stops, load cases, controller timing, and an independently verified emergency-stop path. No physical robot or ROS controller has been validated by this example.
