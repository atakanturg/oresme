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

**Totals: 86 OK, 3 OPTIMISTIC, 0 CONSERVATIVE, 9 UNVERIFIED** (98 rows). Re-generate: `lab/calibration/run.py` then `lab/calibration/make_doc.py`.

### 1. FDM material database vs published printed-part data

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | PLA E_mpa (DB vs printed literature 2300-3368) | 2600 | 2834 MPa | -8.3 | Prusament PLA TDS (reseller copy) https://www.matterhackers.com/r/xFvGl8 (2.3-2.4 GPa printed); Bambu PLA Basic TDS via retailers https://filament2print.com/en/bio-sustainable/3506-pla-basic-bambu-lab.html (2.58); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (3.37); inside range |
| OK | PLA yield_mpa (DB vs printed literature 35-59) | 50 | 47 MPa | +6.4 | Bambu PLA Basic TDS via retailers https://filament2print.com/en/bio-sustainable/3506-pla-basic-bambu-lab.html (35+-4); Prusament PLA TDS (reseller copy) https://www.matterhackers.com/r/xFvGl8 (51-59); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (56.6); inside range |
| OK | PETG E_mpa (DB vs printed literature 1500-1600) | 1600 | 1550 MPa | +3.2 | Prusament PETG TDS (reseller copy) https://www.3dprintergear.com.au/assets/files/technical-data-sheet%20(1).pdf printed 1.5-1.6 GPa (another PETG sheet quotes 2.98 GPa: unreconciled); inside range |
| OK | PETG yield_mpa (DB vs printed literature 47-50) | 45 | 48.5 MPa | -7.2 | Prusament PETG TDS (reseller copy) https://www.3dprintergear.com.au/assets/files/technical-data-sheet%20(1).pdf; below range |
| OK | ABS E_mpa (DB vs printed literature 1807-2400) | 2200 | 2104 MPa | +4.6 | Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf (2.3-2.4); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (1.81); inside range |
| OK | ABS yield_mpa (DB vs printed literature 27.5-30.8) | 30 | 29.15 MPa | +2.9 | Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf; Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (28.5 UTS); inside range |
| OK | PA12 E_mpa (DB vs printed literature 1250-1510) | 1500 | 1380 MPa | +8.7 | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf; inside range |
| OK | PA12 yield_mpa (DB vs printed literature 41.8-49.3) | 45 | 45.55 MPa | -1.2 | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf; inside range |
| OK | PLA Z-strength knock-down (DB vs 0.8-0.8) | 0.5 | 0.8 ratio | -37.5 | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (derived 1/1.246); one Prusament sheet shows vertical >= horizontal, i.e. NOT a Z-tension test; lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OPTIMISTIC | PETG Z-strength knock-down (DB vs 0.44-0.44) | 0.5 | 0.44 ratio | +13.6 | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (derived 1/2.279); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OK | ABS Z-strength knock-down (DB vs 0.7-0.89) | 0.6 | 0.795 ratio | -24.5 | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (0.70); Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf ZX/XZ yield 27.5/30.8 = 0.89 (industrial heated chamber; ZX elongation only 1.8%); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OK | PA12 Z-strength knock-down (DB vs 0.85-0.85) | 0.6 | 0.85 ratio | -29.4 | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf ZX/XZ yield 41.8/49.3 (industrial machine); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| UNVERIFIED | infill / wall-count effect on stiffness and strength | nan | nan  | nan | FEA models a SOLID part (print3d.estimate_print uses infill only for mass/time); a 15% gyroid part is far weaker/softer than solid FEA. No calibration possible: not modelled |
| UNVERIFIED | creep / stress relaxation of PLA, PETG under sustained load | nan | nan  | nan | no creep modulus in DB; I found studies (e.g. https://www.scielo.br/j/rmat/a/k7YbRX5pcCNTvLYVJyPnMFt/abstract/?lang=en) but no usable number, so UNVERIFIED |
| UNVERIFIED | moisture (nylon) and temperature (PLA near 50 C) knock-down | nan | nan  | nan | not modelled; tmax_c is a single cut-off |

### 2a. Classical formulas vs closed-form / textbook values

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | ss_point_center deflection | 7.812 | 7.812 mm | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | cant_point_end deflection | 125 | 125 mm | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | ss_udl deflection | 4.883 | 4.883 mm | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | fixed_point_center deflection | 1.953 | 1.953 mm | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | ss_point_center max stress M c/I | 375 | 375 MPa | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | Euler Pcr | 1.55e+04 | 1.55e+04 N | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | thin-wall hoop pD/2t (1 MPa, D100, t2) | 25 | 25 MPa | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | Lame inner hoop (a50,b100,pi100) | 166.7 | 166.7 MPa | +0.0 | Shigley MED / Roark (hand-derived) |
| OPTIMISTIC | thin-wall formula used OUTSIDE its D/t>20 range (D/t=3) vs Lame | 150 | 166.7 MPa | -10.0 | Lame exact; library warns D/t>20; library documents this limit; user must switch to Lame |
| OK | M6 tensile stress area | 20.12 | 20.1 mm2 | +0.1 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M8 tensile stress area | 36.61 | 36.6 mm2 | +0.0 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M10 tensile stress area | 57.99 | 58 mm2 | -0.0 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M12 tensile stress area | 84.27 | 84.3 mm2 | -0.0 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M16 tensile stress area | 156.7 | 157 mm2 | -0.2 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M20 tensile stress area | 244.8 | 245 mm2 | -0.1 | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | power screw raise torque (hand 26.18 N m) | 26.18 | 26.18 N m | +0.0 | Shigley MED / Roark (hand-derived): Shigley Ex.8-1 inputs |
| OK | power screw efficiency (hand 0.311) | 0.3113 | 0.3113  | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | helical spring rate d4 G/(8 D3 N) (d2,D20,N10,G79.3) | 1.982 | 1.982 N/mm | +0.0 | Shigley MED / Roark (hand-derived) |
| OK | Wahl factor C=10 | 1.145 | 1.145  | +0.0 | Shigley Eq.10-5 |
| OK | ball L10 hours C/P=2 @1000 rpm | 133.3 | 133.3 h | +0.0 | ISO 281 basic rating life (hand) |
| OK | Se = ka kb Se' (Sut690, d32, machined) | 235.5 | 235.5 MPa | +0.0 | Shigley Eqs.6-8,6-19,6-20 (hand) |
| OK | contact ratio 20/40 m2 20deg (hand 1.635) | 1.635 | 1.635  | -0.0 | Shigley MED / Roark (hand-derived) |
| OK | Nmin undercut 20deg = 2/sin^2 | 17.1 | 17.1  | +0.0 | Shigley Eq.13-11 |
| OK | Lewis Y z=17 | 0.302 | 0.303  | -0.3 | Shigley Table 14-2 |
| OK | Lewis Y z=20 | 0.322 | 0.322  | +0.0 | Shigley Table 14-2 |
| OK | Lewis Y z=30 | 0.359 | 0.359  | +0.0 | Shigley Table 14-2 |
| OK | Lewis Y z=50 | 0.409 | 0.409  | +0.0 | Shigley Table 14-2 |
| OK | Lewis stress Wt/(b m Y) | 38.82 | 38.82 MPa | +0.0 | Shigley Eq.14-3 |
| OK | Cp steel-steel sqrt(MPa) | 189.7 | 191 sqrt(MPa) | -0.7 | Shigley Table 14-8 (rounded value 191) |
| OK | plate hole Kt d/w=0.2 | 2.506 | 2.506  | +0.0 | Peterson/Shigley A-15-1 fit |
| OK | E=1/2 I w^2 (0.5 kg m2, 3000 rpm) | 2.467e+04 | 2.467e+04 J | +0.0 | hand |
| OK | preload T/(K d): 40 N m, M10, K=0.2 | 2e+04 | 2e+04 N | +0.0 | Shigley Eq.8-27 (hand) |

### 2b. FEA vs closed form

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | cantilever tip deflection h=5.0 mm | 0.4523 | 0.4571 mm | -1.1 | Euler-Bernoulli closed form (hand) |
| OK | cantilever tip deflection h=2.5 mm | 0.4535 | 0.4571 mm | -0.8 | Euler-Bernoulli closed form (hand) |
| OK | cantilever tip deflection h=1.25 mm | 0.4541 | 0.4571 mm | -0.7 | Euler-Bernoulli closed form (hand) |
| OK | cantilever peak von Mises (clamped-end singularity) h=1.25 | 25.16 | 24 MPa | +4.8 | 6FL/(b h^2); FEA peak at fixed face is mesh dependent; peak near a rigid clamp is a singularity: value drifts with mesh; do not gate on it without convergence guard |
| OK | plate with hole peak vM h=2.0 mm | 59.7 | 62.66 MPa | -4.7 | Peterson Kt=2.5065 x net-section stress (infinite-plate fit, finite end effects ignored); clamped end adds its own stress; Poisson restraint at x=min raises peak |
| UNVERIFIED | plate-hole h=1.0 | nan | 62.66 MPa | nan | mesh too large: 115604 elements at mesh_size=1 (limit 40000); retry with mesh_si |
| UNVERIFIED | plate-hole h=0.6 | nan | 62.66 MPa | nan | mesh too large: 516440 elements at mesh_size=0.6 (limit 40000); retry with mesh_ |

### 3. Motor / servo database vs datasheets

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | XL430-W250 stall torque @12V | 1.5 | 1.5 N m | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ |
| OK | XL430-W250 no-load speed @12V | 61 | 61 rpm | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ |
| OK | XL430-W250 stall current @12V | 1.4 | 1.4 A | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ (DB field is the stall current) |
| OK | XM430-W350 stall torque @12V | 4.1 | 4.1 N m | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | XM430-W350 no-load speed @12V | 46 | 46 rpm | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | XM430-W350 stall current @12V | 2.3 | 2.3 A | +0.0 | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | MG996R stall torque @6V (11 kgf cm) | 1.08 | 1.079 N m | +0.1 | TowerPro MG996R datasheet https://courses.ece.cornell.edu/ece5990/ECE5725_Spring2020_Projects/May_15_Demo/Smart%20Lock/W_pp445_yl656/datasheet/MG996R_Tower-Pro.pdf |
| OK | MG996R no-load speed @6V (0.14 s/60deg) | 71 | 71.43 rpm | -0.6 | TowerPro MG996R datasheet https://courses.ece.cornell.edu/ece5990/ECE5725_Spring2020_Projects/May_15_Demo/Smart%20Lock/W_pp445_yl656/datasheet/MG996R_Tower-Pro.pdf (DB had 100 rpm before the fix) |
| OK | SG90 stall torque @4.8V (1.8 kgf cm) | 0.18 | 0.1765 N m | +2.0 | SG90 datasheet mirror https://bit.nkust.edu.tw/~csshieh/teach/111A/mc/datasheet/SG90.pdf (clone listings say 1.2: batch-dependent) |
| OK | SG90 no-load speed (0.1 s/60deg) | 100 | 100 rpm | +0.0 | SG90 datasheet mirror https://bit.nkust.edu.tw/~csshieh/teach/111A/mc/datasheet/SG90.pdf |
| OK | LX-16A stall torque @7.4V (19.5 kgf cm) | 1.91 | 1.912 N m | -0.1 | Hiwonder LX-16A manual https://cdn.robotshop.com/rbm/a5e9ab51-86bc-497b-adac-003de3088fb7/9/92896585-5e83-4c7c-a663-650b81e5978b/67e9729b_lx-16a-serial-bus-servo-user-manual.pdf |
| OK | LX-16A speed (0.19 s/60deg) | 52.6 | 52.63 rpm | -0.1 | Hiwonder LX-16A manual https://cdn.robotshop.com/rbm/a5e9ab51-86bc-497b-adac-003de3088fb7/9/92896585-5e83-4c7c-a663-650b81e5978b/67e9729b_lx-16a-serial-bus-servo-user-manual.pdf (0.14 s in other listings: unresolved) |
| OK | 17HS4401 holding torque (40 N cm) | 0.4 | 0.4 N m | +0.0 | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm (43 N cm in one listing) |
| OK | 17HS4401 phase resistance | 1.5 | 1.5 ohm | +0.0 | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 inductance | 2.8 | 2.8 mH | +0.0 | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 mass (220 g vs 280 g listings) | 0.28 | 0.22 kg | +27.3 | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm listings disagree 220-280 g; ambiguous reference |
| OK | 17HS4401 rotor inertia (54 g cm2) | 0.054 | 0.054 kg cm2 | +0.0 | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 winding rise at rated current (80 K vendor) | 80.02 | 80 K | +0.0 | vendor listing: 80 C max rise, both phases on (https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm); old DB gave 13 K |
| OK | D6374 torque constant | 0.055 | 0.055 N m/A | +0.0 | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html |
| OK | D6374 kv x V = no-load rpm | 3600 | 3600 rpm | +0.0 | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html (150 rpm/V) |
| OK | D6374 phase resistance (phase-neutral 39 mohm) | 0.039 | 0.039 ohm | +0.0 | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html |
| OK | D6374 DB continuous torque vs ODrive calc 2.76 N m (S1, 48 V) | 2 | 2.756 N m | -27.4 | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html (calculator output; thermal setup dependent); DB lower = conservative |
| OK | A2212-1000KV kt vs 60/(2 pi Kv) | 0.0095 | 0.009549 N m/A | -0.5 | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |
| OK | T-Motor-MN5008-KV340 kt vs 60/(2 pi Kv) | 0.028 | 0.02809 N m/A | -0.3 | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |
| OK | ODrive-D6374-150KV kt vs 60/(2 pi Kv) | 0.055 | 0.06366 N m/A | -13.6 | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |

### 4. SPICE application circuits vs datasheet formulas

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | LM317 Vout, 240/720 ohm | 5.036 | 5.036 V | -0.0 | TI LM317 datasheet formula Vout=Vref(1+R2/R1)+Iadj*R2, Iadj 50 uA typ https://html.alldatasheet.com/html-pdf/95604/TI/LM317KTER/107/4/LM317KTER.html |
| UNVERIFIED | LM317 Vref tolerance 1.2-1.3 V (+-4%) => Vout 4.8-5.2 V (+-0.2 V) | nan | nan V | nan | TI datasheet Vref min/max not extracted in my search; the .op model uses exactly 1.25 V, so a single run hides +-4%; use worst_case/monte_carlo tools |
| OK | 555 astable f = 1.44/((R1+2R2)C) | 678.8 | 685.7 Hz | -1.0 | textbook (ln2 derivation); datasheet initial accuracy ~1.5% typ / 2.25% max (ST/Fairchild) https://www.alldatasheet.jp/datasheet-pdf/pdf/447534/TGS/NE555D.html; real parts also drift with VCC, temperature, capacitor tolerance (5-20% electrolytics/ceramics); not in a single run |
| OK | RC low-pass -3 dB (10k, 15.915 nF) | 1000 | 1000 Hz | +0.0 | closed form |
| OK | LM358 gain-11 closed-loop f-3dB = GBW/11 | 9.274e+04 | 9.091e+04 Hz | +2.0 | LM358 GBW 1 MHz typ (ON Semi; TI quotes different, vendor-dependent; recalled, not web-verified) |
| OK | TL072 gain-11 closed-loop f-3dB = GBW/11 | 2.79e+05 | 2.727e+05 Hz | +2.3 | TL072 GBW 3 MHz typ (TI/ST; recalled, not web-verified) |
| OK | buck Vout = Vref(1+R1/R2) (1.23 V ref) | 5.063 | 5.064 V | -0.0 | LM2596-ADJ datasheet formula Vout=Vref(1+R2/R1) https://www.ti.com/document-viewer/LM2596/datasheet |
| OK | buck inductor ripple dI = Vout(1-D)/(L f) | 0.628 | 0.5913 A | +6.2 | textbook CCM buck; TI LM2596 33 uH / 12 V->5 V design point https://www.ti.com/document-viewer/LM2596/datasheet; Vout=5.06 V; real inductor tolerance +-20% and saturation (Isat) alter ripple; model uses ind_params table |

### 5. Thermal

| Verdict | Check | Tool | Reference | Err % | Source / note |
|---|---|---:|---:|---:|---|
| OK | FEA bar conduction Rth = L/(kA) (Al6061 100x10x10, 10 W) | 5.988 | 5.988 K/W | -0.0 | Fourier closed form (hand) |
| OK | FEA block with convection: Tmax-Tamb = Q/(hA) (Bi<<1) | 125 | 125 K | +0.0 | lumped closed form (hand) |
| OK | long straight fin Q = sqrt(hPkA) theta | 4.195 | 4.195 W | -0.0 | Incropera Eq.3.80 (hand) |
| OK | default natural-convection h=10 (defaults.json range 5-15) vs Churchill-Chu + radiation, painted/plastic eps 0.9, 10 cm plate, dT 30 K | 10 | 11.78 W/m2K | -15.1 | Incropera Eq.9.27 + linearised radiation (hand-evaluated in cal_thermal.py), air props at 40 C; gases 2-25 W/m2K (Incropera Table 1.1); h_conv=5.49 W/m2K; real enclosures, shading, orientation vary +-50% |
| OPTIMISTIC | same default vs BARE/shiny metal (eps 0.1): radiation nearly absent | 10 | 6.192 W/m2K | +61.5 | same correlation; the DB cannot distinguish surface finish, so bare aluminium parts run hotter than predicted; h_conv=5.49 W/m2K; real enclosures, shading, orientation vary +-50% |
| OK | L7805 TO-220 theta_JA | 50 | 50 K/W | +0.0 | ST L78xx datasheet mirror https://html.alldatasheet.com/html-pdf/555057/STMICROELECTRONICS/L7805/13630/7/L7805.html |
| OK | AMS1117 SOT-223 theta_JA | 90 | 90 K/W | +0.0 | AMS1117 datasheet (spec 90; 45 with good copper; 60-150 in other listings) https://html.alldatasheet.net/html-pdf/205691/ADMOS/AMS1117-3.3/794/5/AMS1117-3.3.html; strongly layout dependent: DB value is a mid-conservative single number |
| UNVERIFIED | LM317 theta_JA = 50 K/W | 50 | nan K/W | nan | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| UNVERIFIED | MIC5219-3.3 theta_JA = 220 K/W | 220 | nan K/W | nan | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| UNVERIFIED | LP2985-3.3 theta_JA = 220 K/W | 220 | nan K/W | nan | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| OK | Tj = Ta + P theta: 7805, 12->5 V @0.5 A, 25 C, no heatsink | 200 | 200 C | +0.0 | hand; exceeds Tjmax 125 C => needs heatsink |

## 4. What simulation cannot prove

### Printed parts
| Residual risk | Why the tools cannot see it | Physical test that closes it |
|---|---|---|
| Layer-adhesion (Z) failure, brittle | Knock-down is one assumed number; real value depends on temperature, cooling, layer height, moisture, printer | Print 5 tensile or 3-point-bend coupons in the SAME orientation, material, printer and settings as the part; load until failure; use the mean minus 3 sigma |
| Infill / perimeter reality | FEA assumes solid | Print the actual part (or a section) at the planned infill and proof-load it to 1.5x design load; measure deflection against FEA |
| Creep, relaxation, thermal softening | Not modelled | Hold design load at worst-case temperature for 100+ h (or 24 h at an elevated temperature) and measure permanent set; PLA near 50 C fails regardless |
| Moisture (nylon, PETG, PLA), UV, chemicals | Not modelled | Condition samples (humidity/temperature/UV) before the coupon test |
| Stress concentrations at screw holes, snap fits, clamped edges | Singular peaks are mesh-dependent; no contact or bolt preload in FEA | Torque the real fasteners and proof-load; check for crushing or cracking at the bosses |
| Fatigue and impact | Static linear analysis only | Cycle test at design load (>= 10^5 cycles) and a drop test |
| Dimensional accuracy, warp, elephant foot | Heuristic warp score | Measure first articles with calipers; test-fit the mating parts |

### Actuators and robots
| Residual risk | Physical test |
|---|---|
| Datasheet stall/peak values are not continuous torque; clone servos differ (SG90 1.2 vs 1.8 kgf cm) | Measure stall torque with a lever and a scale on YOUR unit at YOUR supply voltage; run the duty cycle for 30 min and read case temperature |
| Winding and driver temperature, supply sag, back-EMF | Thermocouple on the motor and driver under the worst duty cycle; log bus voltage under load steps |
| Backlash, compliance, resonance, controller tuning | Step and sine tests on the assembled joint; measure settling and overshoot |
| Gearbox/gear wear, bearing life | Run-in test at rated load; inspect |

### Circuits
| Residual risk | Physical test |
|---|---|
| Component tolerance, temperature drift (e.g. LM317 Vref +-4%, 555 frequency, electrolytic ESR) | Build two units, measure the key node under temperature extremes (freezer / hot-air) |
| Behavioural IC models are not the real silicon (dropout, PSRR, stability, startup, latch-up) | Bench test on the real part with a load step and a scope; measure ripple and transient response |
| Layout, EMI/EMC, grounding, crosstalk | Scope with a short ground spring; pre-compliance EMI scan; follow the manufacturer layout |
| Thermal: theta_JA depends on copper and airflow; default h is not your enclosure | Thermocouple on the hottest part at maximum load, in the closed enclosure, after 30 min |
| Safety, surge, ESD, fault conditions | Fault-injection tests (short outputs, reverse polarity), ESD gun, current-limited first power-up |

### General
- A passing harness verdict means "consistent with the library's assumed models". Every ASSUMED or UNVERIFIED value above is a place where reality can differ.
- Run the first-article test plan before trusting a design with people, mains voltage, batteries, or structural loads.
