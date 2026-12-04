# Mechanical design knowledge pack (Oresme)

Confidence note: most numbers come from vendor guides and secondary summaries, not standards text. Where sources disagree, both values are listed. "Unverified" = found only in a secondary source.

## 1. Design decomposition (order of decisions)
Professional practice (synthesis; no single authoritative source, treat as heuristic):
1. Requirements first: loads (magnitude, direction, duty), environment, interfaces/mounting, envelope, quantity, material, process (FDM vs CNC). Underspecified prompts are the dominant failure: a CADEngBench result shows 1/60 passes at one level vs 20/60 when better specified. https://icml.cc/virtual/2026/73498 (via search summary; unverified)
2. Choose process and material before geometry; process fixes min feature sizes (section 2).
3. Datums, mounting interfaces and fixed-size features (bolts, bearings, mating parts) before free-form body.
4. Primary body/stock, then load paths, then secondary features (holes, pockets), then fillets/chamfers last.
5. Hand-calc sizing (beam/plate/bolt) before CAD detail; FEA only to confirm (section 3).
6. DFM check, then tolerance scheme (ISO 2768 default unless a fit matters), then test plan (section 5).

## 2. DFM numeric rules
### FDM (0.4 mm nozzle)
- Vertical wall min 0.8 mm, recommended 1.2 mm (multiples of extrusion width). https://www.cadcrowd.com/blog/design-for-3d-printing-dfam-rules-for-fdm-sla-and-sls-parts-that-actually-work/
- Disagreement: ~2x nozzle with floor 1.5-2 mm for structural parts. https://www.amfg.ai/post/designing-for-fdm-3d-printing-top-10-tips ; table giving 0.75 mm supported / 1.0 mm unsupported (unverified origin). https://www.raise3d.com/?p=59793 ; lab tests: <=0.4 mm not printable. https://fab.cba.mit.edu/classes/863.20/CBA/people/group/reports/3d.html
- Overhang: <=45 deg from vertical prints without support. https://printpal.io/docs/3d-printing-design-guide ; lab tests on Prusa show cohesion loss at ~50 deg. https://fab.cba.mit.edu/classes/863.20/CBA/people/group/reports/3d.html
- Holes print undersized: enlarge by 2-4% for holes up to 10 mm (e.g. 5 mm -> 5.3 mm). https://grabcad.com/tutorials/3d-printing-design-guidelines
- Min printable hole about 2.0 mm (depends on depth). https://www.amf.uzh.ch/dam/jcr:fd1ee024-1a98-488b-89ec-ffd85befa786/Design-Guideline-FDM.pdf
- Moving-joint clearance about 0.2 mm (anything >0.2 mm worked in lab tests). https://fab.cba.mit.edu/classes/863.20/CBA/people/group/reports/3d.html
- General dimensional tolerance +-0.5% (+-0.5 mm floor), unverified origin. https://www.raise3d.com/?p=59793
- Anisotropy: Z (across-layer) strength can be about 30-55% of XY (PLA Z 15-30 MPa vs XY 40-60 MPa). Orient layers parallel to the main tensile load. https://facfox.com/docs/kb/how-3d-printing-direction-orientation-affects-strength ; https://formlabs.com/blog/isotropy-in-3d-printing-comparing-fdm-sla-sls/
- No authoritative source found for FDM min edge distance, fillet radius or safety factors; assumptions below are ours.

### CNC
- Default tolerance ISO 2768-m (about +-0.1 mm); Xometry follows ISO 2768/ISO 286 unless called out. https://xometry.pro/wp-content/uploads/2023/07/TR-EN-CNC-Machining-Design-Guide.pdf ; https://www.core77.com/posts/144950/5-CNC-Machining-Pitfalls-Industrial-Designers-Make-And-How-to-Avoid-Them-in-CAD
- Min wall: metal 0.8 mm recommended (0.5 feasible), plastic 1.5 mm (1.0 feasible). https://hubs.com/knowledge-base/how-design-parts-cnc-machining ; Xometry EU quotes 0.794 mm metal. https://xometry.eu/en/?p=1161 ; some shops say 0.5-0.8 mm. https://www.wevolver.com/article/design-tips-for-cnc-machining
- Internal vertical corner radius >= 1/3 of cavity depth; or T-bone/dog-bone relief for square corners. https://hubs.com/knowledge-base/how-design-parts-cnc-machining ; https://www.core77.com/posts/144950/5-CNC-Machining-Pitfalls-Industrial-Designers-Make-And-How-to-Avoid-Them-in-CAD
- Make corner radius about 30% larger than the expected tool radius. https://www.rapiddirect.com/blog/common-cnc-design-mistakes-guide/
- Cavity depth <= 4x feature width (Hubs), Xometry EU wording ambiguous. https://hubs.com/knowledge-base/how-design-parts-cnc-machining ; https://xometry.eu/en/?p=1161
- Hole depth: standard <= 4x diameter, up to 10x achievable (Xometry EU); stricter 3:1 plus 25% extra depth for blind holes (RapidDirect). https://xometry.eu/en/?p=1161 ; https://www.rapiddirect.com/blog/common-cnc-design-mistakes-guide/
- Thread length <= 3x hole diameter (single IMAL source). https://wiki.imal.org/howto/good-cnc-design-practice
- Setups: critical features reachable in <=2 setups; fixturable without special tooling. https://www.dfma.com/resources/pdf/dfm-design-review-checklist.pdf
- No sourced value found for hole edge distance; common 1-2x hole diameter rule is our assumption.

## 3. FEA verification and validation
- Terminology (ASME V&V 10): verification = solving the equations right (code + numerical error); validation = right equations vs physical reality. The standard gives framework, not a step-by-step recipe. https://webstore.ansi.org/standards/asme/ansiasme102006r2016 ; https://dynamore.de/de/download/papers/forum06/keynote/an-overview-of-the-asme-guide-for-verification-and
- Hand-calc cross-check: compare to beam/plate/axial closed form (Roark, Shigley); disagreement over ~10-20% on displacement means a model error until proven otherwise (our heuristic; no source). Check reaction force sum equals applied load.
- Mesh convergence: refine at least 3 levels; peak quantity change between refinements within 2-5% (NAFEMS per secondary source, unverified); 3% when element size is halved (DNVGL-RP-F112, unverified). https://www.mirrorreview.com/?p=128707 ; https://askdrq.com/academy/results/mesh-convergence
- Singularities: point loads/supports, sharp re-entrant corners, BC transitions give stress that keeps rising under refinement. Do not report that peak; use surface loads, add fillets, or read stress away from the singularity. https://askdrq.com/academy/results/singularities ; https://www.padtinc.com/wp-content/uploads/2024/01/PADT-Geometric_Singularities_in_Finite_Element_Problems_2023_01_09.pdf
- Displacement converges faster than stress; stress at a singularity is not meaningful, displacement and global stiffness are.
- Verification checklist: converged mesh, physically valid BCs, load combinations, stress interpretation. https://www.mirrorreview.com/?p=128707
- Do NOT trust: linear results beyond yield or with large deflection; FDM parts modelled as isotropic (use knockdown on Z); stress from over-constrained (fully fixed) supports; unit mismatches; single-mesh results; safety factors double-counted. https://www.mirrorreview.com/?p=128707 (double counting)

## 4. Beginner/LLM CAD failure modes
- Runnable code is not correct: 39/40 on easy tasks but 2/40 on parametric integrity. https://icml.cc/virtual/2026/73498 (unverified summary)
- Overlap and multi-component spatial errors exceed watertightness errors; disconnected multi-body solids. https://arxiv.org/pdf/2605.28579 ; https://arxiv.org/pdf/2604.24479
- Thin features breaking connectivity, self-intersections, misplaced holes; models cannot reliably detect these from images. https://arxiv.org/pdf/2604.24479
- Simplifying sweeps/lofts into extrudes; misreading industrial parameters. BenchCAD via https://benchmarklist.com/models/gpt-5.3/ (secondary)
- Our observations (no source): wrong units, features on wrong face/plane, holes through the wrong wall, fillets that fail on thin walls, ignoring process limits, treating FEA colour plots as truth.

## 5. Review and test before release
- DFM review early, not after CAD sign-off: parts pass CAD review yet fail at the shop. https://www.getleo.ai/blog/dfm-guidelines-mechanical-engineers-checklist
- Checklist items: uniform wall thickness (+-10% target for moulding), draft >=1 deg (moulding only), setups, fixturing. https://www.dfma.com/resources/pdf/dfm-design-review-checklist.pdf
- Release gate questions: DFMEA done, verification plan defined, tests/methods/acceptance criteria explicit. https://www.coirubber.com/wp-content/uploads/2015/02/A-2-Design-Info-Checklist.pdf
- Prototype test plan (ours; no standard found): print one, measure critical dims vs tolerance, fit-check mating parts, proof-load to 1.5x design load, record failure location versus FEA hot spot.

## CHECKS WE SHOULD IMPLEMENT
1. min_wall_thickness_mm (ray-sampled) >= 1.2 mm FDM recommended, hard floor 0.8 mm; CNC metal >= 0.8, plastic >= 1.5. cadcrowd / Hubs URLs above.
2. fdm_overhang_angle_deg (from vertical, unsupported faces) <= 45; warn 45-50. printpal / MIT CBA.
3. fdm_hole_diameter_mm >= 2.0; compensated designed diameter = nominal x 1.02-1.04 (<=10 mm holes). UZH / GrabCAD.
4. fdm_moving_clearance_mm >= 0.2. MIT CBA.
5. fdm_layer_alignment: principal tensile direction must not be parallel to build Z; else allowable stress knockdown <= 0.5x XY. facfox / Formlabs.
6. cnc_internal_corner_radius_mm >= cavity_depth/3 (or relief cut present). Hubs.
7. cnc_cavity_depth_over_width <= 4. Hubs.
8. cnc_hole_depth_over_diameter <= 4 (warn to 10; blind hole extra depth +25%). Xometry EU / RapidDirect.
9. cnc_thread_length_over_diameter <= 3. IMAL (weak source).
10. cnc_setups_count <= 2 for critical features. DFMA checklist.
11. default_tolerance_class = ISO 2768-m (+-0.1 mm); tighter only on declared fit features. Xometry PDF.
12. geometry_validity: single connected solid, volume > 0, no self-intersection, no overlapping components (boolean intersect volume == 0 for assemblies). MUSE / Zero-to-CAD.
13. bbox_dims_vs_spec_error_pct <= 1 against every stated requirement dimension (unit check). Our rule.
14. fea_mesh_convergence_pct: peak von Mises or displacement change between last two refinements <= 5% (target 3%), at least 3 levels. NAFEMS-via-Mirror Review.
15. fea_singularity_flag: peak stress increases >10% per refinement level, or location at point load/re-entrant corner => exclude from pass/fail, report displacement only. askdrq / PADT.
16. fea_handcalc_ratio: |FEA - analytic| / analytic <= 0.15 on displacement for a beam/plate idealisation. Our heuristic.
17. fea_reaction_balance_pct: |sum reactions - applied load| / applied <= 1%. Our rule.
18. fea_safety_factor >= 2 (FDM, using Z-knocked-down yield) on converged non-singular stress; report as unvalidated until prototype test. Our rule.
19. release_gate: every stated requirement has a measured value, an acceptance criterion and a test method before "done". coirubber checklist.
20. iso_fit: hole-basis ISO 286 fits (H7/g6 sliding, H7/k6 transition, H7/p6 press); clearance from IT grade + fundamental deviation tables (tools/fits.py). FDM fits are assumed print values (slip ~0.25 mm diametral, PLA 0.4 nozzle), calibrate with a coupon.
21. stack_up: gate worst case (stack_wc_min/max) against limits; RSS/Monte-Carlo (tolerance = +/-3 sigma, assumed) are advisory statistics. Dimension chain is fixed by the spec.
22. clearance_hole: ISO 273 medium series (M3 3.4, M4 4.5, M5 5.5, M6 6.6); tapping drill M3 2.5, M4 3.3, M5 4.2. Hole below fine clearance but >= nominal -> advice P-STD-1.
