# Architecture

Flow: objective -> `specify_project` (harness-owned spec: requirements, material, load cases, standards) -> design agent
(any provider, tool calls) -> tools write a hash-stamped measurement ledger -> `finish` gate -> delivery report (REPORT.md).

Intent stage (vague prompt -> Brief): `harness/intent.py` makes one provider call, then deterministic post-processing
(provenance, bounds, metric mapping, question cap). Typical values come only from `harness/defaults.json`. `app/plan.py`
implements `oresme plan` and `new --plan / --decompose / --variants`. `harness/review.py` implements `oresme review`
(REVIEW.md). Defaults and inferred items are listed in REPORT.md under "Assumptions made on your behalf".

## Integrity rules
The agent may change the design. It may not change the stimulus, the standard, or the measurement.
- The model never supplies a measurement; only tools write the ledger.
- Requirements, material and load cases are fixed by the spec; the agent cannot invent an easier load case
  (`test_fea_load_case_is_harness_owned`).
- Ledger entries carry the design hash; measurements of an older design cannot satisfy a requirement
  (`test_stale_measurement_cannot_pass`).
- Delivery is decided by the gate, not by the model's claim; the model cannot self-certify
  (`test_model_cannot_self_certify`). Assumed or untested values never count as a pass.
- Hard floors block a design regardless of the model's claim (e.g. unprintable wall, unconverged FEA;
  `test_hard_floor_blocks_unprintable_wall_and_unconverged_fea`).

The tests live in `tests/test_agent.py` and `tests/test_harness.py`. Each new domain follows the same pattern: metrics added
to `harness/spec.py` (METRICS), a tool in `src/oresme/tools/`, GATE or ADVICE rules in `harness/rules.py`, and control
designs (a known-bad design must fail, a known-good one must pass).

## Tools
Agent tool methods (`t_*`) in `src/oresme/agent/tools.py`: `calc`, `status`, `finish`, `set_design`, `build`, `print_check`,
`orient`, `slice`, `mfg_check`, `flat_pattern`, `tune`, `size_motor`, `set_robot`, `robot_check`, `mechanism_check`, `fit`, `stackup`, `part`,
`set_materials`, `compare_materials`, `fea`, `modal`, `buckle`, `thermal`, `set_frame`, `frame_check`.

Electronics tool methods (`t_*`) in `src/oresme/agent/etools.py`: `set_circuit`, `claim`, `erc`, `layout`, `simulate`,
`worst_case`, `monte_carlo`, `temp_sweep`, `loop_gain`.

Modules in `src/oresme/tools/`:
- Mechanical: `cad.py` and `_cad_worker.py` (build123d, B-rep metrics, gear sweep, assembly metrics), `fea.py` (linear-elastic
  FEA, gmsh + scikit-fem), `modal_thermal.py` (modal, buckling, steady thermal), `dfm.py` (mesh DFM), `mfg.py` (CNC / sheet metal / mould / cast DFM + flat pattern DXF; spec `process`), `assembly.py`,
  `mechanism.py`, `multimat.py`, `standard_parts.py`, `frames.py` (structural frames: profile library, beam-element solver, cut list, solid generation; loads/supports are spec-owned FrameCase), `fits.py`, `preview.py`.
- Export: `_export_worker.py` (STEP, IGES, 3MF, DXF, SVG, glTF, BREP), `_motion_anim.py`.
- Printing: `print3d.py` (orientation, overhang, bridge, bed contact, warp), `slicer.py` (PrusaSlicer CLI; output is SIMULATED).
- Actuators and robots: `actuators.py` (motor sizing, gear ratio, thermal, drives), `robot.py` (kinematic checks).
- Electronics: `circuit.py` (DSL -> KiCad schematic and SPICE), `spice.py` (ngspice), `kicad.py` (kicad-cli ERC/DRC),
  `pcb.py` (layout, Gerber/drill), `parts.py`, `power.py`, `eseries.py`, `stackup.py`, `sexpr.py`.

Harness modules in `src/oresme/harness/`: `spec.py`, `rules.py`, `validation.py`, `loop.py`, `tune.py`, `requirements.py`,
`history.py`, `cad_backend.py`, `intent.py`, `review.py`, `defaults.json`.

## Status
Measured on the lab tasks (`lab/`, protocol in `lab/PROTOCOL.md`): Codex-only, n=3. Single-discipline tasks saturate: the
baseline agent already passes the hidden checks, so the harness adds little. The harness lift shows mainly on tightened
tasks at the frontier of model capability. See README "Honest status" for what is and is not verified.

Known limits: FEA supports planar face loads and supports only (no contact, bolts, plasticity or dynamics beyond modal);
peak stress is mesh-dependent near singularities; the motor database and chip models hold typical, unverified values.
