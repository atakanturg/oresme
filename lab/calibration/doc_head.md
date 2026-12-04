# Calibration: how far can Oresme's predictions be trusted?

Status: first calibration pass, n=1 run, 2026-10-30. Generated tables below come from `lab/calibration/run.py` (deterministic; FEA + ngspice).
Tests: `tests/test_calibration.py` (only references I am confident of).

## 0. Read this first (blunt version)

- This suite checks that Oresme's **library constants and solvers agree with independent references**. It cannot show that a printed part or a
  circuit will work. Most closed-form rows agree to 6+ digits because the library implements those same formulas: that is regression
  protection, not validation. Nothing here replaces a physical test (section "What simulation cannot prove").
- Reference quality varies. Closed forms and Shigley-style numbers were derived by hand arithmetic. Published numbers (datasheets, papers) were found
  with web search snippets; **I did not open every PDF**, several URLs are reseller copies or aggregator mirrors, and some sources disagree with each
  other (noted per row). Rows that I could not verify are marked UNVERIFIED and are never passes.
- The SPICE IC models are behavioural macro-models built from datasheet-typical numbers. Agreement with a datasheet formula shows the macro-model
  reproduces its own inputs. It is not evidence a real LM317/555/LM2596 behaves that way (tolerance, parasitics, layout, stability).
- Verdict legend: OK = within the row tolerance; OPTIMISTIC = tool is on the unsafe side beyond tolerance; CONSERVATIVE = safe side beyond tolerance;
  UNVERIFIED = no usable reference or effect not modelled.

## 1. Where the library was optimistic, and what I changed

| Fix | Before | After | Evidence |
|---|---|---|---|
| `calc/materials.py` PLA `E_mpa` | 3500 | 2600 | printed-part data 2.3-3.4 GPa (Prusament 2.3-2.4, Bambu 2.58, Tymrak 3.37); 3500 is the neat-resin value. Deflection was under-predicted up to ~35% vs typical prints |
| PETG `E_mpa` | 2100 | 1600 | Prusament PETG printed 1.5-1.6 GPa |
| PETG `z_strength` | 0.55 | 0.50 | one P1S study gives 0.44 (single printer, not peer reviewed); other sources (Prusa) do not test true Z tension |
| ABS `yield_mpa` / `uts_mpa` | 40 / 42 | 30 / 32 | Stratasys ABS-M30 yield 30.8 (XZ) / 27.5 (ZX), Tymrak 28.5. 40 is an injection-moulded value. Note: the same `ABS` entry is used for injection-mould DFM, which is now conservative |
| ASA `yield_mpa` / `uts_mpa` | 40 / 44 | 30 / 34 | no printed-ASA datasheet found; lowered with ABS (ASSUMED) |
| `data/motors.json` MG996R `no_load_rpm` | 100 | 71 | datasheet 0.14 s/60 deg at 6 V (the 100 rpm figure was the SG90's). 40% optimistic speed |
| `data/motors.json` stepper `rth_c_w` (all 10 steppers) | 3.0 | 80 K / (2 I^2 R), e.g. 9.23 for 17HS4401 | vendor listings: 80 K rise at rated current, both phases on; old value gave 13 K rise instead of 80 K (6x optimistic). Applied to the NEMA family by assumption |
| `tools/actuators.py` `motor_thermal_check` | single-phase copper loss | 2 phases for steppers | stepper kt = holding torque / rated current with both phases energised |
| `data/motors.json` | LX-16A absent | added (19.5 kgf cm @7.4 V, 52.6 rpm, mass unverified) | Hiwonder manual; speed listings disagree (0.19 vs 0.14 s/60 deg), slower used |

Tests run after the edits: `test_materials, test_calc, test_features, test_print3d, test_actuators_robot, test_calibration` pass (see final report for the broader run).

## 2. Findings that were NOT fixed (open optimism or gaps)

1. **Infill and wall count are not in the strength model.** `infill` only drives mass/time estimates (`print3d.estimate_print`); the FEA treats a printed part as solid.
   A 15% gyroid part is much weaker and softer. Unquantified here (no calibration data collected).
2. **No creep or relaxation.** PLA/PETG under sustained load deform over time; `tmax_c` is a single cut-off. I found creep studies but no number I trust: UNVERIFIED.
3. **Z-strength knock-downs are single numbers** (PETG 0.50 still sits above the 0.44 of the one P1S study: that row stays OPTIMISTIC; I did not lower it further on one unreviewed source) for a range of 0.44-1.0 in the literature (printer, chamber temperature, layer height, moisture). Fracture in Z is brittle
   (ABS ZX elongation 1.8% in Stratasys data), which a linear stress/yield check does not capture.
4. **Default natural-convection h = 10 W/m2K** (`harness/defaults.json`) is fine for painted/plastic surfaces (Churchill-Chu + radiation gives ~12) but ~60% optimistic for bare, shiny metal (~6), because radiation vanishes.
5. **Regulator theta_JA** for LM317, MIC5219, LP2985 are not verified against datasheets; theta_JA depends on copper area by 2x or more.
6. **BLDC kt convention is mixed** in the DB (9.55/Kv for hobby motors, ODrive's 8.27/Kv for the D6374, ~13% apart). Check which current definition the sizing assumes.
7. **Clamped-end FEA peak stress** is a singularity: it drifted 5% high here but is mesh dependent. The plate-with-hole case at h < 2 mm exceeds the element limit; only the coarse mesh ran (-5% vs Peterson).
8. Stepper pull-out curves (`ts_points`) and `rated_torque_nm` (0.8 x holding) remain ASSUMED; I did not find the vendor torque-speed curves.
9. Thin-wall pressure formula is optimistic by 10% at D/t = 3 (documented limit; use Lame there).

## 3. Results
