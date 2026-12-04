# Deterministic calibration results

Single-run checks against hand-derived closed forms and published datasheet/paper numbers (URLs per row). Agreement shows the library reproduces its references; it does not establish that a built part or circuit will work.

The deliberately out-of-domain thin-wall pressure case (D/t = 3) is a domain-limit control, not an expected pass. The clamped-edge FEA peak stress is marked mesh-sensitive and is not a stable acceptance target.

| Suite | Status | Rows | OK | Optimistic | Conservative | Unverified |
|---|---:|---:|---:|---:|---:|---:|
| cal_formulas | completed | 32 | 31 | 1 | 0 | 0 |
| cal_fea | completed | 7 | 5 | 0 | 0 | 2 |
| cal_materials | completed | 15 | 11 | 1 | 0 | 3 |
| cal_actuators | completed | 25 | 25 | 0 | 0 | 0 |
| cal_spice | completed | 8 | 7 | 0 | 0 | 1 |
| cal_thermal | completed | 11 | 7 | 1 | 0 | 3 |

## cal_formulas

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | ss_point_center deflection | 7.812499999999998 | 7.812499999999998 mm | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | cant_point_end deflection | 124.99999999999997 | 124.99999999999997 mm | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | ss_udl deflection | 4.8828125 | 4.8828125 mm | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | fixed_point_center deflection | 1.9531249999999996 | 1.9531249999999996 mm | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | ss_point_center max stress M c/I | 375.0 | 375.0 MPa | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | Euler Pcr | 15503.13834014991 | 15503.13834014991 N | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | thin-wall hoop pD/2t (1 MPa, D100, t2) | 25.0 | 25.0 MPa | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | Lame inner hoop (a50,b100,pi100) | 166.66666666666669 | 166.66666666666666 MPa | 1.7053025658242404e-14% | Shigley MED / Roark (hand-derived) |
| OPTIMISTIC | thin-wall formula used OUTSIDE its D/t>20 range (D/t=3) vs Lame | 150.0 | 166.66666666666669 MPa | -10.00000000000001% | Lame exact; library warns D/t>20; library documents this limit; user must switch to Lame |
| OK | M6 tensile stress area | 20.1233297739974 | 20.1 mm2 | 0.11606852735024815% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M8 tensile stress area | 36.60846284207682 | 36.6 mm2 | 0.02312251933556533% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M10 tensile stress area | 57.98947542534723 | 58.0 mm2 | -0.01814581836684485% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M12 tensile stress area | 84.26636752380863 | 84.3 mm2 | -0.039896175790476336% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M16 tensile stress area | 156.66814448611206 | 157.0 mm2 | -0.21137293878213037% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | M20 tensile stress area | 244.79397575955002 | 245.0 mm2 | -0.08409152671427651% | ISO 898-1 / ISO 724 / Shigley Table 8-1 (coarse pitch) |
| OK | power screw raise torque (hand 26.18 N m) | 26.176954744992933 | 26.176954744992933 N m | 0.0% | Shigley MED / Roark (hand-derived): Shigley Ex.8-1 inputs |
| OK | power screw efficiency (hand 0.311) | 0.31129415799840937 | 0.3112941579984093  | 1.7832378091573914e-14% | Shigley MED / Roark (hand-derived) |
| OK | helical spring rate d4 G/(8 D3 N) (d2,D20,N10,G79.3) | 1.9825 | 1.9825 N/mm | 0.0% | Shigley MED / Roark (hand-derived) |
| OK | Wahl factor C=10 | 1.1448333333333331 | 1.1448333333333331  | 0.0% | Shigley Eq.10-5 |
| OK | ball L10 hours C/P=2 @1000 rpm | 133.33333333333334 | 133.33333333333334 h | 0.0% | ISO 281 basic rating life (hand) |
| OK | Se = ka kb Se' (Sut690, d32, machined) | 235.54357665217336 | 235.54357665217336 MPa | 0.0% | Shigley Eqs.6-8,6-19,6-20 (hand) |
| OK | contact ratio 20/40 m2 20deg (hand 1.635) | 1.6351859635714583 | 1.6355  | -0.019201249070110924% | Shigley MED / Roark (hand-derived) |
| OK | Nmin undercut 20deg = 2/sin^2 | 17.09726434082606 | 17.09726434082606  | 0.0% | Shigley Eq.13-11 |
| OK | Lewis Y z=17 | 0.302 | 0.303  | -0.33003300330033036% | Shigley Table 14-2 |
| OK | Lewis Y z=20 | 0.322 | 0.322  | 0.0% | Shigley Table 14-2 |
| OK | Lewis Y z=30 | 0.359 | 0.359  | 0.0% | Shigley Table 14-2 |
| OK | Lewis Y z=50 | 0.409 | 0.409  | 0.0% | Shigley Table 14-2 |
| OK | Lewis stress Wt/(b m Y) | 38.81987577639752 | 38.81987577639752 MPa | 0.0% | Shigley Eq.14-3 |
| OK | Cp steel-steel sqrt(MPa) | 189.68694731093876 | 191.0 sqrt(MPa) | -0.6874621408697578% | Shigley Table 14-8 (rounded value 191) |
| OK | plate hole Kt d/w=0.2 | 2.506464 | 2.506464  | 0.0% | Peterson/Shigley A-15-1 fit |
| OK | E=1/2 I w^2 (0.5 kg m2, 3000 rpm) | 24674.011002723397 | 24674.011002723397 J | 0.0% | hand |
| OK | preload T/(K d): 40 N m, M10, K=0.2 | 20000.0 | 20000.0 N | 0.0% | Shigley Eq.8-27 (hand) |

## cal_fea

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | cantilever tip deflection h=5.0 mm | 0.45233191698032926 | 0.45714285714285713 mm | -1.0523931605529706% | Euler-Bernoulli closed form (hand) |
| OK | cantilever tip deflection h=2.5 mm | 0.4534858848383879 | 0.45714285714285713 mm | -0.7999626916026393% | Euler-Bernoulli closed form (hand) |
| OK | cantilever tip deflection h=1.25 mm | 0.45408755311113647 | 0.45714285714285713 mm | -0.6683477569388949% | Euler-Bernoulli closed form (hand) |
| OK | cantilever peak von Mises (clamped-end singularity) h=1.25 | 25.15793016368103 | 24.0 MPa | 4.824709015337625% | 6FL/(b h^2); FEA peak at fixed face is mesh dependent; peak near a rigid clamp is a singularity: value drifts with mesh; do not gate on it without convergence guard |
| OK | plate with hole peak vM h=2.0 mm | 59.704303626610994 | 62.66159999999999 MPa | -4.719471531829701% | Peterson Kt=2.5065 x net-section stress (infinite-plate fit, finite end effects ignored); clamped end adds its own stress; Poisson restraint at x=min raises peak |
| UNVERIFIED | plate-hole h=1.0 | nan | 62.66159999999999 MPa | nan% | mesh too large: 115604 elements at mesh_size=1 (limit 40000); retry with mesh_si |
| UNVERIFIED | plate-hole h=0.6 | nan | 62.66159999999999 MPa | nan% | mesh too large: 516440 elements at mesh_size=0.6 (limit 40000); retry with mesh_ |

## cal_materials

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | PLA E_mpa (DB vs printed literature 2300-3368) | 2600 | 2834.0 MPa | -8.256880733944955% | Prusament PLA TDS (reseller copy) https://www.matterhackers.com/r/xFvGl8 (2.3-2.4 GPa printed); Bambu PLA Basic TDS via retailers https://filament2print.com/en/bio-sustainable/3506-pla-basic-bambu-lab.html (2.58); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (3.37); inside range |
| OK | PLA yield_mpa (DB vs printed literature 35-59) | 50 | 47.0 MPa | 6.382978723404255% | Bambu PLA Basic TDS via retailers https://filament2print.com/en/bio-sustainable/3506-pla-basic-bambu-lab.html (35+-4); Prusament PLA TDS (reseller copy) https://www.matterhackers.com/r/xFvGl8 (51-59); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (56.6); inside range |
| OK | PETG E_mpa (DB vs printed literature 1500-1600) | 1600 | 1550.0 MPa | 3.225806451612903% | Prusament PETG TDS (reseller copy) https://www.3dprintergear.com.au/assets/files/technical-data-sheet%20(1).pdf printed 1.5-1.6 GPa (another PETG sheet quotes 2.98 GPa: unreconciled); inside range |
| OK | PETG yield_mpa (DB vs printed literature 47-50) | 45 | 48.5 MPa | -7.216494845360824% | Prusament PETG TDS (reseller copy) https://www.3dprintergear.com.au/assets/files/technical-data-sheet%20(1).pdf; below range |
| OK | ABS E_mpa (DB vs printed literature 1807-2400) | 2200 | 2103.5 MPa | 4.587592108390777% | Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf (2.3-2.4); Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (1.81); inside range |
| OK | ABS yield_mpa (DB vs printed literature 27.5-30.8) | 30 | 29.15 MPa | 2.9159519725557512% | Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf; Tymrak, Kreiger, Pearce, Mater. Des. 58 (2014) https://digitalcommons.mtu.edu/materials_fp/49 (28.5 UTS); inside range |
| OK | PA12 E_mpa (DB vs printed literature 1250-1510) | 1500 | 1380.0 MPa | 8.695652173913043% | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf; inside range |
| OK | PA12 yield_mpa (DB vs printed literature 41.8-49.3) | 45 | 45.55 MPa | -1.2074643249176666% | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf; inside range |
| OK | PLA Z-strength knock-down (DB vs 0.8-0.8) | 0.5 | 0.8 ratio | -37.50000000000001% | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (derived 1/1.246); one Prusament sheet shows vertical >= horizontal, i.e. NOT a Z-tension test; lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OPTIMISTIC | PETG Z-strength knock-down (DB vs 0.44-0.44) | 0.5 | 0.44 ratio | 13.636363636363635% | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (derived 1/2.279); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OK | ABS Z-strength knock-down (DB vs 0.7-0.89) | 0.6 | 0.7949999999999999 ratio | -24.528301886792452% | Sacramento State MS thesis (Bambu P1S, single printer, not peer reviewed) https://scholars.csus.edu/esploro/outputs/graduate/Mechanical-and-FEA-comparison-of-FDM/99258311232901671 (0.70); Stratasys ABS-M30 datasheet https://go.stratasys.com/rs/533-LAV-099/images/MDS_FDM_ABS-M30_A4_0920a.pdf ZX/XZ yield 27.5/30.8 = 0.89 (industrial heated chamber; ZX elongation only 1.8%); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| OK | PA12 Z-strength knock-down (DB vs 0.85-0.85) | 0.6 | 0.85 ratio | -29.411764705882355% | Stratasys FDM Nylon 12 datasheet https://go.stratasys.com/rs/533-LAV-099/images/12_FDM_Nylon_12_A4_0921a.pdf ZX/XZ yield 41.8/49.3 (industrial machine); lower = safer; DB is at or below the literature => not optimistic, but literature spread is wide and printer/chamber dependent |
| UNVERIFIED | infill / wall-count effect on stiffness and strength | nan | nan  | nan% | FEA models a SOLID part (print3d.estimate_print uses infill only for mass/time); a 15% gyroid part is far weaker/softer than solid FEA. No calibration possible: not modelled |
| UNVERIFIED | creep / stress relaxation of PLA, PETG under sustained load | nan | nan  | nan% | no creep modulus in DB; I found studies (e.g. https://www.scielo.br/j/rmat/a/k7YbRX5pcCNTvLYVJyPnMFt/abstract/?lang=en) but no usable number, so UNVERIFIED |
| UNVERIFIED | moisture (nylon) and temperature (PLA near 50 C) knock-down | nan | nan  | nan% | not modelled; tmax_c is a single cut-off |

## cal_actuators

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | XL430-W250 stall torque @12V | 1.5 | 1.5 N m | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ |
| OK | XL430-W250 no-load speed @12V | 61 | 61 rpm | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ |
| OK | XL430-W250 stall current @12V | 1.4 | 1.4 A | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xl430-w250/ (DB field is the stall current) |
| OK | XM430-W350 stall torque @12V | 4.1 | 4.1 N m | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | XM430-W350 no-load speed @12V | 46 | 46 rpm | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | XM430-W350 stall current @12V | 2.3 | 2.3 A | 0.0% | https://emanual.robotis.com/docs/en/dxl/x/xm430-w350 |
| OK | MG996R stall torque @6V (11 kgf cm) | 1.08 | 1.0787315 N m | 0.11759181965114737% | TowerPro MG996R datasheet https://courses.ece.cornell.edu/ece5990/ECE5725_Spring2020_Projects/May_15_Demo/Smart%20Lock/W_pp445_yl656/datasheet/MG996R_Tower-Pro.pdf |
| OK | MG996R no-load speed @6V (0.14 s/60deg) | 71 | 71.42857142857143 rpm | -0.6000000000000028% | TowerPro MG996R datasheet https://courses.ece.cornell.edu/ece5990/ECE5725_Spring2020_Projects/May_15_Demo/Smart%20Lock/W_pp445_yl656/datasheet/MG996R_Tower-Pro.pdf (DB had 100 rpm before the fix) |
| OK | SG90 stall torque @4.8V (1.8 kgf cm) | 0.18 | 0.1765197 N m | 1.9716212977928198% | SG90 datasheet mirror https://bit.nkust.edu.tw/~csshieh/teach/111A/mc/datasheet/SG90.pdf (clone listings say 1.2: batch-dependent) |
| OK | SG90 no-load speed (0.1 s/60deg) | 100 | 100 rpm | 0.0% | SG90 datasheet mirror https://bit.nkust.edu.tw/~csshieh/teach/111A/mc/datasheet/SG90.pdf |
| OK | LX-16A stall torque @7.4V (19.5 kgf cm) | 1.91 | 1.91229675 N m | -0.12010426729011492% | Hiwonder LX-16A manual https://cdn.robotshop.com/rbm/a5e9ab51-86bc-497b-adac-003de3088fb7/9/92896585-5e83-4c7c-a663-650b81e5978b/67e9729b_lx-16a-serial-bus-servo-user-manual.pdf |
| OK | LX-16A speed (0.19 s/60deg) | 52.6 | 52.63157894736842 rpm | -0.05999999999999091% | Hiwonder LX-16A manual https://cdn.robotshop.com/rbm/a5e9ab51-86bc-497b-adac-003de3088fb7/9/92896585-5e83-4c7c-a663-650b81e5978b/67e9729b_lx-16a-serial-bus-servo-user-manual.pdf (0.14 s in other listings: unresolved) |
| OK | 17HS4401 holding torque (40 N cm) | 0.4 | 0.4 N m | 0.0% | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm (43 N cm in one listing) |
| OK | 17HS4401 phase resistance | 1.5 | 1.5 ohm | 0.0% | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 inductance | 2.8 | 2.8 mH | 0.0% | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 mass (220 g vs 280 g listings) | 0.28 | 0.22 kg | 27.27272727272728% | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm listings disagree 220-280 g; ambiguous reference |
| OK | 17HS4401 rotor inertia (54 g cm2) | 0.054 | 0.054 kg cm2 | 0.0% | 17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm |
| OK | 17HS4401 winding rise at rated current (80 K vendor) | 80.02009894504019 | 80.0 K | 0.025123681300236456% | vendor listing: 80 C max rise, both phases on (https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm); old DB gave 13 K |
| OK | D6374 torque constant | 0.055 | 0.055 N m/A | 0.0% | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html |
| OK | D6374 kv x V = no-load rpm | 3600 | 3600 rpm | 0.0% | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html (150 rpm/V) |
| OK | D6374 phase resistance (phase-neutral 39 mohm) | 0.039 | 0.039 ohm | 0.0% | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html |
| OK | D6374 DB continuous torque vs ODrive calc 2.76 N m (S1, 48 V) | 2.0 | 2.756 N m | -27.4310595065312% | ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html (calculator output; thermal setup dependent); DB lower = conservative |
| OK | A2212-1000KV kt vs 60/(2 pi Kv) | 0.0095 | 0.009549296585513721 N m/A | -0.5162326363232292% | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |
| OK | T-Motor-MN5008-KV340 kt vs 60/(2 pi Kv) | 0.028 | 0.02808616642798153 N m/A | -0.3067931260838979% | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |
| OK | ODrive-D6374-150KV kt vs 60/(2 pi Kv) | 0.055 | 0.06366197723675814 N m/A | -13.606202026280686% | physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions; kt convention differs ~13%: check which current (line/Iq) the sizing uses |

## cal_spice

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | LM317 Vout, 240/720 ohm | 5.035981 | 5.036 V | -0.0003772835583794926% | TI LM317 datasheet formula Vout=Vref(1+R2/R1)+Iadj*R2, Iadj 50 uA typ https://html.alldatasheet.com/html-pdf/95604/TI/LM317KTER/107/4/LM317KTER.html |
| UNVERIFIED | LM317 Vref tolerance 1.2-1.3 V (+-4%) => Vout 4.8-5.2 V (+-0.2 V) | nan | nan V | nan% | TI datasheet Vref min/max not extracted in my search; the .op model uses exactly 1.25 V, so a single run hides +-4%; use worst_case/monte_carlo tools |
| OK | 555 astable f = 1.44/((R1+2R2)C) | 678.8082841763 | 685.7142857142858 Hz | -1.0071252242895856% | textbook (ln2 derivation); datasheet initial accuracy ~1.5% typ / 2.25% max (ST/Fairchild) https://www.alldatasheet.jp/datasheet-pdf/pdf/447534/TGS/NE555D.html; real parts also drift with VCC, temperature, capacitor tolerance (5-20% electrolytics/ceramics); not in a single run |
| OK | RC low-pass -3 dB (10k, 15.915 nF) | 1000.0311493878003 | 1000.0310593270208 Hz | 9.005798234437746e-06% | closed form |
| OK | LM358 gain-11 closed-loop f-3dB = GBW/11 | 92744.38042194762 | 90909.09090909091 Hz | 2.0188184641423734% | LM358 GBW 1 MHz typ (ON Semi; TI quotes different, vendor-dependent; recalled, not web-verified) |
| OK | TL072 gain-11 closed-loop f-3dB = GBW/11 | 279013.73344644246 | 272727.2727272727 Hz | 2.3050355970289114% | TL072 GBW 3 MHz typ (TI/ST; recalled, not web-verified) |
| OK | buck Vout = Vref(1+R1/R2) (1.23 V ref) | 5.063186939428253 | 5.0635 V | -0.006182691255988136% | LM2596-ADJ datasheet formula Vout=Vref(1+R2/R1) https://www.ti.com/document-viewer/LM2596/datasheet |
| OK | buck inductor ripple dI = Vout(1-D)/(L f) | 0.6279501659999999 | 0.5912858802953231 A | 6.200771391051045% | textbook CCM buck; TI LM2596 33 uH / 12 V->5 V design point https://www.ti.com/document-viewer/LM2596/datasheet; Vout=5.06 V; real inductor tolerance +-20% and saturation (Isat) alter ripple; model uses ind_params table |

## cal_thermal

| Verdict | Check | Tool | Reference | Error | Source / note |
|---|---|---:|---:|---:|---|
| OK | FEA bar conduction Rth = L/(kA) (Al6061 100x10x10, 10 W) | 5.988023952095624 | 5.9880239520958085 K/W | -3.085176558670355e-12% | Fourier closed form (hand) |
| OK | FEA block with convection: Tmax-Tamb = Q/(hA) (Bi<<1) | 125.04824024582274 | 125.0 K | 0.03859219665819182% | lumped closed form (hand) |
| OK | long straight fin Q = sqrt(hPkA) theta | 4.195006003156189 | 4.195235392680606 W | -0.005467858247394808% | Incropera Eq.3.80 (hand) |
| OK | default natural-convection h=10 (defaults.json range 5-15) vs Churchill-Chu + radiation, painted/plastic eps 0.9, 10 cm plate, dT 30 K | 10.0 | 11.77656569412774 W/m2K | -15.08560084722837% | Incropera Eq.9.27 + linearised radiation (hand-evaluated in cal_thermal.py), air props at 40 C; gases 2-25 W/m2K (Incropera Table 1.1); h_conv=5.49 W/m2K; real enclosures, shading, orientation vary +-50% |
| OPTIMISTIC | same default vs BARE/shiny metal (eps 0.1): radiation nearly absent | 10.0 | 6.192048803949782 W/m2K | 61.49743512391574% | same correlation; the DB cannot distinguish surface finish, so bare aluminium parts run hotter than predicted; h_conv=5.49 W/m2K; real enclosures, shading, orientation vary +-50% |
| OK | L7805 TO-220 theta_JA | 50 | 50.0 K/W | 0.0% | ST L78xx datasheet mirror https://html.alldatasheet.com/html-pdf/555057/STMICROELECTRONICS/L7805/13630/7/L7805.html |
| OK | AMS1117 SOT-223 theta_JA | 90 | 90.0 K/W | 0.0% | AMS1117 datasheet (spec 90; 45 with good copper; 60-150 in other listings) https://html.alldatasheet.net/html-pdf/205691/ADMOS/AMS1117-3.3/794/5/AMS1117-3.3.html; strongly layout dependent: DB value is a mid-conservative single number |
| UNVERIFIED | LM317 theta_JA = 50 K/W | 50.0 | nan K/W | nan% | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| UNVERIFIED | MIC5219-3.3 theta_JA = 220 K/W | 220.0 | nan K/W | nan% | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| UNVERIFIED | LP2985-3.3 theta_JA = 220 K/W | 220.0 | nan K/W | nan% | no datasheet value verified (TI LM317 TO-220 lists a much lower RthJA than 50 in some revisions; not confirmed) |
| OK | Tj = Ta + P theta: 7805, 12->5 V @0.5 A, 25 C, no heatsink | 200.0 | 200.0 C | 0.0% | hand; exceeds Tjmax 125 C => needs heatsink |
