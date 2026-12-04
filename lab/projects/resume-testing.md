# Per-file test run

Completed (UTC): 2026-10-29T14:29:17.923769+00:00
Isolation: one pytest subprocess per test file; collection also isolated per file; timeout: 180 s/file.

Files: 51 passed, 1 failed, 0 crashed, 0 timed out / collection timed out (52 total).
Tests: 443 collected; 442 passed, 1 failed, 0 errors, 0 skipped.

| Test file | Status | Collected | Passed | Failed | Errors | Skipped | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| `tests/test_actuators_robot.py` | passed | 10 | 10 | 0 | 0 | 0 | 3.01 |
| `tests/test_agent.py` | passed | 7 | 7 | 0 | 0 | 0 | 41.3 |
| `tests/test_app_config.py` | passed | 5 | 5 | 0 | 0 | 0 | 0.27 |
| `tests/test_app_project.py` | passed | 10 | 10 | 0 | 0 | 0 | 20.55 |
| `tests/test_app_readback.py` | passed | 16 | 16 | 0 | 0 | 0 | 23.13 |
| `tests/test_app_ui.py` | passed | 11 | 11 | 0 | 0 | 0 | 9.3 |
| `tests/test_assembly.py` | passed | 3 | 3 | 0 | 0 | 0 | 10.54 |
| `tests/test_assembly_mates.py` | passed | 12 | 12 | 0 | 0 | 0 | 16.76 |
| `tests/test_assembly_motion.py` | passed | 8 | 8 | 0 | 0 | 0 | 54.29 |
| `tests/test_auto_verify.py` | passed | 3 | 3 | 0 | 0 | 0 | 4.54 |
| `tests/test_cad.py` | passed | 5 | 5 | 0 | 0 | 0 | 6.86 |
| `tests/test_calc.py` | passed | 5 | 5 | 0 | 0 | 0 | 0.5 |
| `tests/test_coach.py` | passed | 4 | 4 | 0 | 0 | 0 | 0.91 |
| `tests/test_codex_usage.py` | passed | 7 | 7 | 0 | 0 | 0 | 0.29 |
| `tests/test_compact_agent.py` | passed | 4 | 4 | 0 | 0 | 0 | 5.56 |
| `tests/test_compact_docs.py` | passed | 2 | 2 | 0 | 0 | 0 | 0.25 |
| `tests/test_defaults_new.py` | passed | 7 | 7 | 0 | 0 | 0 | 0.51 |
| `tests/test_detail.py` | passed | 10 | 10 | 0 | 0 | 0 | 16.66 |
| `tests/test_dfm.py` | passed | 3 | 3 | 0 | 0 | 0 | 6.59 |
| `tests/test_electronics.py` | passed | 10 | 10 | 0 | 0 | 0 | 7.89 |
| `tests/test_export.py` | failed | 2 | 1 | 1 | 0 | 0 | 29.89 |
| `tests/test_fea.py` | passed | 7 | 7 | 0 | 0 | 0 | 29.22 |
| `tests/test_features.py` | passed | 3 | 3 | 0 | 0 | 0 | 20.45 |
| `tests/test_fits.py` | passed | 6 | 6 | 0 | 0 | 0 | 2.37 |
| `tests/test_frames.py` | passed | 19 | 19 | 0 | 0 | 0 | 80.28 |
| `tests/test_functional_circuits.py` | passed | 1 | 1 | 0 | 0 | 0 | 25.85 |
| `tests/test_functional_print.py` | passed | 7 | 7 | 0 | 0 | 0 | 13.2 |
| `tests/test_harness.py` | passed | 5 | 5 | 0 | 0 | 0 | 0.27 |
| `tests/test_hbridge_truth.py` | passed | 2 | 2 | 0 | 0 | 0 | 4.38 |
| `tests/test_intent.py` | passed | 21 | 21 | 0 | 0 | 0 | 8.58 |
| `tests/test_lab.py` | passed | 4 | 4 | 0 | 0 | 0 | 6.43 |
| `tests/test_lowtier_runner.py` | passed | 9 | 9 | 0 | 0 | 0 | 0.98 |
| `tests/test_machine.py` | passed | 27 | 27 | 0 | 0 | 0 | 0.78 |
| `tests/test_materials.py` | passed | 8 | 8 | 0 | 0 | 0 | 39.23 |
| `tests/test_mech_demos.py` | passed | 2 | 2 | 0 | 0 | 0 | 13.41 |
| `tests/test_mech_library.py` | passed | 21 | 21 | 0 | 0 | 0 | 1.8 |
| `tests/test_mfg.py` | passed | 13 | 13 | 0 | 0 | 0 | 10.31 |
| `tests/test_modal_thermal.py` | passed | 5 | 5 | 0 | 0 | 0 | 10.97 |
| `tests/test_motion.py` | passed | 2 | 2 | 0 | 0 | 0 | 14.53 |
| `tests/test_motion_metrics.py` | passed | 22 | 22 | 0 | 0 | 0 | 12.65 |
| `tests/test_parts.py` | passed | 13 | 13 | 0 | 0 | 0 | 32.56 |
| `tests/test_pcb.py` | passed | 20 | 20 | 0 | 0 | 0 | 34.57 |
| `tests/test_pincheck.py` | passed | 13 | 13 | 0 | 0 | 0 | 0.26 |
| `tests/test_pipeline.py` | passed | 4 | 4 | 0 | 0 | 0 | 23.32 |
| `tests/test_power.py` | passed | 11 | 11 | 0 | 0 | 0 | 46.14 |
| `tests/test_print3d.py` | passed | 17 | 17 | 0 | 0 | 0 | 14.88 |
| `tests/test_probes.py` | passed | 10 | 10 | 0 | 0 | 0 | 35.92 |
| `tests/test_registry_concurrency.py` | passed | 6 | 6 | 0 | 0 | 0 | 0.51 |
| `tests/test_review_tools.py` | passed | 10 | 10 | 0 | 0 | 0 | 2.57 |
| `tests/test_spice.py` | passed | 3 | 3 | 0 | 0 | 0 | 0.31 |
| `tests/test_tierb.py` | passed | 4 | 4 | 0 | 0 | 0 | 20.96 |
| `tests/test_tune.py` | passed | 4 | 4 | 0 | 0 | 0 | 11.61 |

## tests/test_export.py: failed

Cause confirmed with a separate export call: `preview_iso.png`, `preview_side.png`, and `preview_cut.png` are returned as `{error: render failed}` because this environment has no OpenGL context for VTK. No export module was changed.

```text
F.                                                                       [100%]
=================================== FAILURES ===================================
______________________ test_mechanical_export_roundtrips _______________________
tests/test_export.py:17: in test_mechanical_export_roundtrips
    assert all(isinstance(v, str) for v in res.values()), res
E   AssertionError: {'step': 'model.step', 'stl': 'model.stl', 'brep': 'model.brep', 'glb': 'model.glb', ...}
E   assert False
E    +  where False = all(<generator object test_mechanical_export_roundtrips.<locals>.<genexpr> at 0x123eabd80>)
=========================== short test summary info ============================
FAILED tests/test_export.py::test_mechanical_export_roundtrips - AssertionErr...
1 failed, 1 passed in 29.24s
```
