# Proportion-first humanoid v3 (continuous assembly)

1,150 mm, 7.77 kg humanoid concept CAD with real actuators (organic/actuators.json) and scaled real hand, head and waist subassemblies (their servos removed). Software evidence only; nothing is built, printed or measured.

## Status (matches `status.json`)

`status.json` = **verified_in_model**, meaning all of these pass on the saved export:
- neutral-pose interference: 0 pairs above the 100 mm3 graze tolerance (`checks.json`);
- joint sweeps at the measured limits: 0/36 poses with new collisions (`checks.json`);
- connectivity (`connectivity.py`, `connectivity.json`): every joint has a mating pair at 0.15-0.6 mm (0.25-0.3 mm built), one connected component through the joint graph, no floating parts;
- MuJoCo stand, weight shift (12 deg hip roll) and 2.5 s single-support hold (`sim_results.json`);
- visual gate `pass` (`review/visual_review.json`).

"Verified in model" is not a safety, strength or hardware statement.

## Design pattern (every revolute joint)
Parent link: coaxial barrel housing around the actuator. Child link: wraps the barrel with a concave cylinder cut at +0.3 mm (ankle: +5.0 mm so the roll axis can move) and is carried by a stub through a 0.3 mm bore, starting 0.3 mm off the actuator face, ending in an outer plate. Shells are solid envelopes; their mass is the 1.6 mm printed-wall mass (area x 1.6 mm x 1.24 g/cm3).

## Measured joint limits (deg, collision-free, left side; right is mirrored, not swept)
hip roll -12.5/17.5, hip pitch -100/25, knee 0/80, ankle pitch +-40, ankle roll -20/7.5 (asymmetric), shoulder roll -10/35, shoulder pitch -60/10, elbow 0/95, neck yaw +-80, neck pitch +-25. Weight shift to the right foot needs 12 deg; weight shift to the other side is limited by ankle roll 7.5 deg.

## Honest limits
- Hip roll AK70-10 takes 8.7-9.6 N.m in weight shift / single support: 2.6-2.9x peak (24.8) but 0.86-0.96x the 8.3 N.m rated. Stance ankle roll (XM430) 2.3 N.m: 1.8x stall, 0.62x assumed rated. Dynamixel rated = assumed 1/3 stall.
- Waist (3 DOF subassembly) is fixed inside the torso, not articulated; hand has no finger actuators; head eyes/jaw undriven; waist yaw motor not modelled.
- Shoulder extension is only 10 deg and elbow flexion 95 deg because of bracket clearances.
- The connectivity gate checks minimum gap between parts of each joint's two links (stub/bore/plate faces), not bearing strength or load path. Inertia is box-approximated; servo PD gains are chosen for the sim.

## Reproduce
```sh
.venv/bin/python lab/projects/humanoid/v3/build_v3.py          # ~2 min
.venv/bin/python lab/projects/humanoid/v3/connectivity.py
.venv/bin/python lab/projects/humanoid/v3/checks.py            # ~15 min, writes measured limits into export/joints.json
.venv/bin/python lab/projects/humanoid/v3/sim_v3.py
.venv/bin/python -m oresme.tools.visual_review lab/projects/humanoid/v3/export/humanoid_v3.step lab/projects/humanoid/v3/review
.venv/bin/python lab/projects/humanoid/v3/evaluate.py
```
Previous versions: `build_v3_prev.py`, `checks_prev.py` (hollow-shell design whose zero-interference status was reached by separating parts).
