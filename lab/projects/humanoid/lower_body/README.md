# Humanoid biped lower body — concept and motion package

This subsystem extends the existing humanoid arm effort with a pelvis and two articulated legs. `design.py` builds 13 named B-rep solids; each leg has hip yaw, hip roll, hip pitch, knee pitch, ankle pitch, and ankle roll. `build_project.py` rebuilds the STEP/GLB/STL exports, URDF/SDF with per-link meshes, bounded motion CSV and ROS 2 trajectory YAML, a rigid-link GIF, and `build/score.json`.

## Rebuild

From the repository root:

```sh
.venv/bin/python lab/projects/humanoid/lower_body/build_project.py
```

Inputs are `robot.json` (joint limits and assumed inertial proxies), `motion.json` (five stopped waypoints and speed/acceleration/jerk caps), and `design.py` (parametric CAD). `robot_visual.json` maps each generated STEP solid to the kinematic link used by the renderer.

## Current screen

The current CAD B-rep is valid and has 13 solids. At the explicitly assumed 1.24 g/cm³ density the CAD-only geometry mass is 3.64 kg; this is not a finished robot mass and does not include a battery, controller, cabling, or purchased actuators. The generated 12-joint alternating-leg articulation sequence is 6.448 s long with 327 samples and a 24°/s peak limit. The fixed joint-space path was sampled by Oresme's CAD collision checker and cleared its 49 sampled poses; it does not establish clearance between samples or elsewhere in the workspace. A calculated gravity-torque screen uses approximate link masses and center-of-mass locations through `oresme.tools.robot.static_torques`; these are not CAD-derived inertias or measured values.

## Limits

This is a kinematic/geometry feasibility model. The GIF shows rigid links following an offline alternating-leg articulation sequence. It does **not** demonstrate a walking gait, balance, stable ground contact, full joint-space collision clearance, real actuator authority, or ROS hardware control. The sampled collision check is only for this fixed path. Link sizes, density, mass, COM, motor rating, clearances, and structural strength remain assumptions. No fatigue, impact, ground pressure, wiring, battery sizing, thermal duty, encoder, firmware, E-stop, or physical test has been performed. Do not fabricate or power this as a release design.
