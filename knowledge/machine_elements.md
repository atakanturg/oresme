# Machine-element notes (loaded for specs with machine cases)

Textbook screening formulas in `src/oresme/calc/machine.py` (Shigley's MED, Roark, Machinery's Handbook, ISO 281/898/286, AGMA 2001). They are
CALCULATED evidence, valid inside the listed assumptions, not certification. Loads and grades come from the spec; you choose the design.

<!-- agent-rules -->
Machine-element rules (knowledge/machine_elements.md). Use `machine_check {case, design}` for spec machine cases; `calc` for sizing first.
- Springs (Shigley ch.10): index C = D/d in 4-12; Na = active coils (squared+ground: Nt = Na+2). Rate k = G d^4/(8 D^3 Na). Static check uses Ssy (0.45 Sut music/hard-drawn);
  keep the solid height at least 15% overrun below the working length (spring_solid_ok); L0/D > 5.26 needs a guide rod (spring_buckling_ok); typical SF static >= 1.2, fatigue >= 1.5.
  Common mistakes: using total instead of active coils, forgetting solid height, mean vs outer diameter, ignoring buckling of long springs.
- Bolts (Shigley ch.8, VDI 2230): preload Fi = T/(K d), K ~ 0.2 dry (+/-25% scatter). Separation SF = Fi_min/((1-C)P) >= 1.5-2; yield SF >= 1.1-1.25 with preload;
  fatigue only matters for cyclic loads; thread engagement >= 1 d in steel, 1.5-2 d in aluminium/plastic (bolt_sf_strip). Slip joints: mu 0.1-0.2, not threads in shear.
  Common mistakes: treating the external load as taken entirely by the bolt (joint constant C is typically 0.1-0.3), ignoring embedding, shear on threads.
- Bearings (ISO 281): L10 = (C/P)^3 Mrev (ball) or ^(10/3) (roller); hours = 1e6 L10/(60 n). P = X V Fr + Y Fa. 90% reliability basic; use a1 for higher. Rotating inner ring load needs
  an interference shaft fit (k5/m5), housing H7. Common mistakes: using static rating C0 for life, ignoring axial load, using too-high a_iso without clean lubricant.
- Shafts (Shigley ch.6-7): DE-Goodman is conservative, DE-Gerber closer to data; apply Kf to alternating AND mean bending. Keyseat Kt ~2.1 bending/3.0 torsion, sharp shoulder 2.7, well-rounded 1.7.
  Run below 0.7 of the first critical speed (Rayleigh). Typical fatigue SF 1.5-2.5. Se uses Marin factors (surface, size, reliability); aluminium has no endurance limit.
- Gears (AGMA 2001 lite): Lewis is a lower bound; AGMA uses Ko Kv Ks Km. 20 deg pinions need z >= 18 to avoid undercut; contact ratio >= 1.2 (1.4 preferred). Contact SF is on stress, load margin = SF^2.
  Steel strength fits only (0.533 HB + 88 MPa bending, 2.22 HB + 200 MPa contact): printed/plastic gears are NOT covered.
- Press and shrink fits: pressure from Lame with RADIAL interference; capacity from the GUARANTEED minimum interference, hub stress from the maximum. Surface roughness flattening reduces effective interference.
- Beams/columns: Euler-Bernoulli, check deflection first (usually governs), add shear for short deep beams; Euler only for slenderness above the Johnson transition; use SF >= 2-3 on buckling.
- Everything in the calc tool is a screening estimate. Say which assumption limits a result, never extrapolate beyond the stated validity range.
<!-- /agent-rules -->

## Typical safety factors (assumed typical)
Static yield 1.5-2.5 (ductile) / 3+ (brittle); fatigue 1.5-2.5; bolt separation 1.5-2; buckling 3; bearings by life not SF; lifting/people: apply the relevant standard instead.

## Validity quick table
| Formula | Valid when | Breaks when |
|---|---|---|
| Wahl / spring rate | 4 <= C <= 12, linear range | close to solid, set, high temperature |
| Bolt preload T = K d Fi | known lubrication | lubricant changes, plated threads, plastics |
| L10 life | 0.01 < P/C < 0.5, constant load | shock loads, contamination, tilt |
| Euler beam | L/h > 8 | deep beams (shear), large deflection |
| Lame / thin wall | thick: any t/D; thin: D/t > 20 | stress risers, plastic yielding |
| Marin endurance | steels, 10^6+ cycles | corrosion, aluminium, polymers |
