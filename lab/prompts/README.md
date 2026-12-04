# Prompt ladder

`ladder.json`: 24 user prompts, 4 tiers x 6 domains (mechanical, electronics, 3d_print, robotics_mechatronics, manufacturing, system_integration). Each entry has id, tier, domain, prompt, expected_object_classes, rubric (blunt human-engineer checks), oresme_tools (module names under src/oresme/tools). Rubrics are for human or judge scoring; none is auto-gated yet.

## Gaps: expected classes missing from `src/oresme/harness/defaults.json` objects
All 12 gaps are tier 1/3/4 `NEW:` entries; every other expected key exists.

| Missing class | Prompt id |
|---|---|
| sheet_metal_bracket | t1-mfg |
| extrusion_frame | t3-mech |
| bench_psu | t3-elec |
| snap_fit | t3-print |
| balancing_robot | t3-robot |
| sheet_metal_enclosure | t3-mfg |
| pet_feeder | t3-sys |
| planetary_gearbox | t4-mech |
| print_in_place_hinge | t4-print |
| motion_plan | t4-robot |
| cnc_housing | t4-mfg |
| pump_system | t4-sys |

Fill order: sheet_metal_bracket, sheet_metal_enclosure, cnc_housing (mfg tool exists, only defaults missing), then extrusion_frame, snap_fit, print_in_place_hinge, then the system-level ones (bench_psu, balancing_robot, pet_feeder, pump_system, planetary_gearbox, motion_plan).

## Recommended cheap run order
Environment for every run:

    ORESME_CODEX_MODEL=gpt-5.6-sol ORESME_CODEX_EFFORT=low

1. Brief-only pass (no model needed, deterministic): compile Briefs for all 24 with `oresme.harness.intent` and check matched_objects against expected classes; this confirms the gaps above before spending tokens.
2. Tier 1, one prompt per domain (6 runs) with objects already in defaults: t1-elec, t1-print, t1-robot, t1-sys, then t1-mech. Run t1-mfg after its default is added.
3. Tier 2 (6 runs), all classes exist.
4. Tier 3: only t3-print and t3-sys's pieces first, then others once gaps are filled.
5. Tier 4: at most one per session, after tiers 1-3 are stable; run t4-print or t4-elec first (best tool coverage), t4-sys last.
Stop at the first tier where more than half the rubric fails and fix the harness before climbing. Compare raw vs harness on a tier-1 subset only.
