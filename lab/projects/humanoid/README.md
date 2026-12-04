# Humanoid shoulder and arm module — concept CAD

This folder is an early parametric subsystem for a humanoid robot: a torso mount, shoulder yaw housing, upper arm (including the shoulder pitch and elbow actuator envelopes), forearm, wrist actuator housing, and tool flange/hand. `design.py` creates six separately labelled solids: `torso_mount`, `shoulder_yaw`, `upper_arm`, `forearm`, `wrist`, and `hand`. Coordinates are millimetres, Z is up, and the arm points along +X in its zero pose.

## Kinematics

The intended joint chain is `torso_mount → shoulder_yaw → upper_arm → forearm → hand`: shoulder yaw about Z, shoulder pitch about Y (offset 45 mm from yaw), elbow pitch about Y, and wrist pitch about Y. The `wrist` yoke follows the forearm as rigid hardware. Nominal center-to-center lengths are 150 mm upper arm and 128 mm forearm. `P` accepts `shoulder_yaw_deg`, `shoulder_pitch_deg`, `elbow_pitch_deg`, and `wrist_pitch_deg` for the rigid component pose. The `MECH` declaration carries the intended animation ranges: yaw ±55°, shoulder pitch −45° to 90°, elbow 0–135°, wrist ±70°.

## Current software result

`build/design.step` is the current exported STEP assembly. `build/detail.json` reports six valid solids, 398.7 g estimated mass at the task density, zero neutral pairwise overlap, and the fixed task score. `build/reference_score.json` records a **PASS** for the hand-authored reference on the current software gates. The task's four-waypoint S-curve is collision-free in the CAD checker (5.917 s), has a calculated peak joint torque of 0.851 N·m, a 45°/s maximum speed, and a simulated gravity-hold margin of 1.55. These are model results for the stated design and checks.

`control/plan_motion.py` generates offline joint-position/velocity/acceleration samples as CSV and ROS 2 `JointTrajectory` YAML. It does not connect to or command a robot. `control/robot.json` lists catalogue motor candidates; that is not a selected or datasheet-verified bill of materials.

## Scope and limits

This is a visualization / kinematics concept and feasibility starting point. The fixed software trajectory passed its sampled collision screen; arbitrary poses and trajectories are not thereby cleared. The cylinders are actuator envelopes, not selected servos. The mounting and flange holes are nominal geometry only. The model has no cable routing, selected bearings, fastener stack-up, hard stops, load-rated links, control electronics, closed-loop firmware, or physical validation. CAD mass properties use the task's assumed material density. It is not a fabrication or operation release.

Before fabrication or powered motion, select and verify actuators against their datasheets, resolve the printed joint clearances and fastener interfaces, check the relieved torso mount's strength, add wiring and power electronics, then implement a closed-loop controller with joint limits, watchdog, and hardware E-stop. Validate link stiffness and torque under physical loads before human-adjacent use.
