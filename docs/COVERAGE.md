# Coverage audit: can Oresme be "great at every aspect" of physical engineering design?

Status: staff-engineer audit, draft. Written from ARCHITECTURE.md, ROADMAP.md, `harness/spec.py` (METRICS), `harness/rules.py`
and the `tools/*.py` listing. Install/licence notes are from memory of each project's public docs and were NOT re-verified by
live web search for this draft: confirm the formula/version and licence before building on any row marked (v).

## 0. Verdict

Short answer: not "every aspect", and honestly not close yet; but the architecture (harness-owned spec, tool-written
hash-stamped ledger, gate separate from model) is the right one to extend, and about 12 additions cover most of the value.

What exists today (all cited by file):
- Mechanical single part: build123d CAD + B-rep metrics (`tools/cad.py`, `_cad_worker.py`), mesh DFM (`tools/dfm.py`),
  linear-elastic static FEA with convergence guard (`tools/fea.py`), 1-D tuning (`harness/tune.py`), gear-pair motion sweep and
  assembly interference/gap (`_cad_worker.py` `gear_sweep`, `assembly_metrics`), STEP/IGES/3MF/DXF/SVG/glTF/BREP export
  (`tools/_export_worker.py`).
- 3D printing: orientation search, overhang/bridge/bed contact/warp/thin-feature, real PrusaSlicer headless slice
  (`tools/print3d.py`, `tools/slicer.py`); FDM/resin rules (`harness/rules.py`).
- Electronics: circuit DSL -> KiCad schematic + SPICE (`tools/circuit.py`), ngspice AC/op/tran metrics (`tools/spice.py`),
  KiCad ERC/DRC via kicad-cli (`tools/kicad.py`), auto-placed/routed PCB with Gerber/drill export (`tools/pcb.py`),
  E-series (`tools/eseries.py`), pint calc library and materials (`calc/core.py`, `calc/materials.py`).
- Not present: any robotics, firmware, thermal, dynamics, fluids, tolerance, standards-part library, BOM/costing, CAM, or
  multi-discipline propagation. `ROADMAP.md` item 4 lists robotics/firmware but nothing is built. The `firmware` pip extra in
  SETUP.md is a placeholder, not a tool in `tools/`.

Structural limits worth stating up front:
1. METRICS is a flat closed vocabulary (`spec.py`). Every new domain needs new metrics AND a "who measures it" owner. That is
   good for integrity but means coverage grows linearly with tool work; there is no shortcut.
2. FEA supports planar face loads/supports only (ARCHITECTURE.md). Contact, bolts, preload, plasticity, large deformation,
   thermal and dynamics are absent. Most "real" mechanical claims (joint stiffness, bolted flange, snap-fit) cannot be verified.
3. Single-part spec (`ProjectSpec` = one material, one set of load cases). Multi-discipline products (a robot arm = CAD + motor +
   PCB + firmware) need a project graph with typed interfaces; that is ROADMAP item 5 and is the hardest unsolved piece.
4. Several tools are explicitly heuristic (warp_risk, `*_est`, mesh-based wall thickness). Honest labelling (ASSUMED never
   passes) is already a strength; keep that discipline for every new domain.
5. "Great at everything" is limited by ground truth, not by tooling: tests, material fatigue data, vendor SOA curves, regulatory
   interpretation and EMC pass/fail cannot be fully computed. Those become `manual_checks` or "pointer only", never gated.

Integrity pattern to reuse for every row (call it the OWN rule): the model may supply design inputs (geometry, netlist, code,
parameters) but the harness must (a) fix the load/stimulus/standard in the spec, (b) run the tool itself in a subprocess,
(c) parse the tool's raw output, (d) hash-stamp it to the design hash, (e) refuse any metric the model typed. Where a
check needs a datasheet/standard table, that table lives in the repo (curated, versioned, cited), not in the prompt.

## 1. Matrix of sub-domains

Legend. Now = what Oresme does today. Tool = best free/open option; Install = macOS without sudo; Lic = licence; CLI = headless
usable. Effort S (<2 days) / M (~1-2 weeks) / L (>2 weeks or research risk). Value = plug-and-play user value 1-5 (a hobbyist/
small-team user who wants a design they can actually build). Risk = how an LLM can game it, and what the harness must own.
"own code" means implement in Oresme with numpy/scipy/trimesh rather than adopt a tool.

### 1a. Mechanical and manufacturing

| Sub-domain | Now (file) | Tool to add | Install (no sudo) | Lic | CLI | Eff | Val | Integrity risk and owned check |
|---|---|---|---|---|---|---|---|---|
| CNC machining DFM | Implemented (`tools/mfg.py`): 3-axis ray visibility (best of 6 setups, unreachable fraction), greedy setup count, min internal radius (gate vs spec `cutter_dia_mm`), pocket depth:width, drill depth:dia, tap-drill recognition, ASSUMED time/cost. Not: tool/holder collision, toolpaths, 5-axis | Own code on B-rep/mesh (internal corner radius, pocket depth:width, tool reach by 3-axis ray visibility, undercuts); FreeCAD CAM for toolpath proof (v) | pip (trimesh, build123d); FreeCAD cask for CAM | LGPL (FreeCAD); MIT | Yes (FreeCADCmd) | M | 4 | Model hides undercuts by splitting solids or fudging fillets. Harness measures from final STEP, fixed tool set in spec (e.g. 6 mm endmill, 3-axis), never from model-declared "machinable" |
| Sheet metal | Implemented (`tools/mfg.py`): constant-thickness detection, bend radius vs material table (assumed), hole-to-edge/bend, end flange, flat pattern + `flat_pattern.dxf` for cylindrical-bend sheets (L/U/Z/hat; K-factor assumed unless spec gives one). Not: hems, cones, forming, bend-relief geometry | Own unfold (k-factor/bend allowance) on build123d; FreeCAD SheetMetal workbench (v); ezdxf flat pattern | pip ezdxf | MIT (ezdxf) | Yes | M | 3 | Model asserts bend radius/k-factor. Spec fixes material, thickness, min bend radius; harness unfolds and checks hole-to-bend, flange length, flat-pattern validity |
| Injection mould DFM | Implemented (`tools/mfg.py`): pull-direction search (13 axes), undercut clusters (gate when process=injection_mold), draft per face, wall ratio, heuristic rib:wall; cast reuses it. Not: flow, gate, shrinkage, cooling | Own on trimesh: draft angle per face vs pull direction, undercut detection via ray casts, uniform-wall and sink-risk (rib:wall) | pip trimesh | MIT | Yes | M | 3 | Gaming = pick a pull direction that hides undercuts. Harness searches pull directions itself and reports the best; no flow simulation (hard, skip or "pointer") |
| Weldments / structural steel / T-slot frames | **Built (v1)**: `tools/frames.py` own 3-D beam solver (numpy/scipy, 6 dof, Euler-Bernoulli or Timoshenko, consistent mass, pinned/bracket joints), profile table (2020/2040/3030/4040 assumed catalogue values, SHS/RHS/CHS/L/FB computed, IPE/HEA nominal), cut list, solids; weld capacity still open | Own: member section tables (AISC/EN profiles, curated CSV), beam FEA via 1-D frame solver (PyNite, v), weld size rule-of-thumb | pip PyNiteFEA | MIT | Yes | M | 2 | Model picks easy section properties. Harness owns the profile table; weld capacity from AWS/Eurocode formula in `calc`, no model numbers |
| Fasteners, threads, bearings, gears, springs (standards) | `gear_sweep` only for 2 spur gears; pint calc | bd_warehouse (threads, ISO fasteners, bearings, flanges, pipes), py_gearworks; own calc for spring (EN 13906 / Wahl), Lewis/AGMA 2001 and ISO 6336 simplified, L10 bearing life (ISO 281) | pip bd_warehouse, py_gearworks | MIT / (v) | Yes | M | 5 | Model hand-draws a "M5" thread of arbitrary pitch. Harness provides only catalogue parts by designation; checks hole vs clearance/tap-drill tables (ISO 273/262) it owns; ratings computed from catalogue data not model |
| Tolerance stack-up and ISO 286 fits | Only per-feature +/- on holes (`dfm.py feature_measurements`), `pair_gap_mm` nominal | Own: ISO 286 IT-grade + fundamental deviation tables, worst-case and RSS/Monte-Carlo (numpy), loop defined in spec; GD&T is representation only | none (pure python) | n/a | Yes | M | 4 | Model chooses tolerances to make stack pass. Spec fixes the loop and the manufacturing process capability (IT grade per process, curated); harness runs worst-case + MC. True GD&T (ASME Y14.5) checking on CAD is unsolved in open source: say so |
| Thermal conduction / heatsink | None | Extend scikit-fem (already used in `fea.py`) to steady/transient heat conduction; own correlations for natural/forced convection (Churchill-Chu, Teertstra) | existing | BSD | Yes | M | 4 | Model sets generous h or ambient. Spec fixes ambient, h model, power; harness solves. Natural convection coefficient is a correlation (+/-30%): label as SIMULATED not MEASURED |
| PCB thermal | None | Own 2-D copper-plane conduction solve on KiCad copper geometry; IPC-2152 trace-rise tables (curated) | existing | n/a | Yes | M | 3 | Model claims thermal vias help. Harness computes from exported copper; spec fixes airflow |
| CFD / airflow | None | OpenFOAM (GPL, no native mac; Docker/conda) or SU2 (LGPL); realistic path: lumped network + correlations first | brew/conda only; Docker not sudo-free | GPL / LGPL | Yes but heavy | L | 2 | Mesh and turbulence-model choices are easy to game and hard to validate. Recommend: DEFER; use correlations with explicit uncertainty. Do not claim CFD pass |
| Modal / vibration | None | Eigenproblem in scikit-fem (mass+stiffness matrices; same mesh as `fea.py`); beam theory cross-check | existing | BSD | Yes | S-M | 4 | Model changes boundary conditions. Harness owns BCs from spec; validate vs cantilever f1 = (1.875^2/2pi)sqrt(EI/mL^3) like existing beam test |
| Buckling | None | Euler/Johnson analytic in `calc`; linear buckling eigen in scikit-fem needs geometric stiffness (M effort) | existing | BSD | Yes | M | 3 | Model picks effective length K. Spec fixes end conditions |
| Fatigue | None | Own: Basquin/S-N, Goodman/Gerber, Peterson Kt chart tables (curated) applied on FEA stress from `fea.py`; cycle count in spec | none | n/a | Yes | M | 3 | Model claims infinite life with no data. Harness owns S-N data (material table); flag peak-stress mesh-dependence already noted in ARCHITECTURE.md |
| Composites | None | Own classical laminate theory (A,B,D matrices; ~200 lines numpy), Tsai-Wu/Hashin | pip numpy | n/a | Yes | M | 2 | Laminate properties supplied by spec (ply database), not by model. Real composite failure (delamination, manufacturing defects) unsolved: pointer only |
| Motors, actuators, gearbox sizing | None | Own: torque-speed-duty, thermal RMS torque, inertia match, reflected inertia, gearbox ratio/efficiency; curated motor/gearbox DB (CSV from public datasheets) | none | n/a | Yes | M | 5 | Model invents a motor spec. Harness holds the DB; duty cycle/load fixed by spec; stall/continuous/peak checks computed. DB curation is the real cost |

### 1b. Electronics

| Sub-domain | Now (file) | Tool to add | Install | Lic | CLI | Eff | Val | Integrity risk and owned check |
|---|---|---|---|---|---|---|---|---|
| Power electronics (buck/boost/LDO) | ngspice generic (`spice.py`, `circuit.py`) | Analytical design equations in `calc` (inductor ripple, Cout, loop gain) + ngspice transient with vendor SPICE models; LDO dropout/PSRR checks | brew ngspice (present) | BSD | Yes | M | 5 | Model uses ideal switch/ideal diode to look good. Harness restricts to a model whitelist and adds parasitics (ESR, Rds_on); efficiency from loss breakdown. Converter stability in SPICE is slow and model-dependent: be honest |
| MOSFET SOA, derating | None | Own: derate checks (Vds, Id, Tj via Rth) from a curated parts table; SOA curves are datasheet graphs, not machine-readable | none | n/a | Yes | M | 4 | Model quotes SOA from memory. Harness owns the part table; unknown part -> manual_check, never pass |
| Analog filters | `ac_metrics`, E-series, lab tasks (rc-lowpass, maxflat, twin-t) | scipy.signal for ideal reference, filter synthesis (Sallen-Key, Butterworth/Bessel) with E-series rounding, Monte-Carlo tolerance sweep via ngspice | pip scipy | BSD | Yes | S | 4 | Largely covered already; gap = component tolerance/temperature spread (spec-fixed 1% R, 5% C Monte Carlo) |
| Op-amp stability and noise | Gain/AC only | ngspice `.noise`, phase margin from AC loop-gain probe (break loop method), real op-amp macromodels (TI/ADI/LT, mixed licence; v) | existing | model-specific | Yes | M | 4 | Model uses ideal op-amp (no GBW). Harness bans ideal behavioural sources for active parts unless spec allows; phase margin extracted by harness probe |
| Digital / MCU firmware | Nothing (placeholder pip extra) | PlatformIO (build), Renode (simulate MCU, MIT) or QEMU, cppcheck/clang-tidy, unity tests | pip platformio; Renode macOS portable; brew cppcheck | Apache / MIT / GPL | Yes | L | 4 | Model writes its own tests that always pass. Harness owns the test vectors and the simulated peripheral stimulus; compile warnings as gate; timing/real-time only with simulated clocks (cycle accuracy is limited). Real hardware behaviour (DMA races, EMC) is unverifiable |
| PCB layout (DRC, impedance, return path, EMC, fab DFM) | DRC/unconnected (`kicad.py`, rules E-PCB-1/2); auto router (`pcb.py`); Gerber/drill export | Own: microstrip/stripline impedance (IPC-2141, Hammerstad) from stackup; plane-split/return-path checker on KiCad zones; fab capability tables (JLCPCB/PCBWay public min trace/via/drill) as DRC rule set; gerbonara for Gerber re-read | pip gerbonara; kicad-cli (present) | Apache (gerbonara); GPL (KiCad) | Yes | M | 5 | Model edits DRC rule file to loosen rules. Harness passes its own `.kicad_dru` for the named fab and ignores any model rule. EMC cannot be verified by software: heuristics (loop area, split planes) as ADVICE only |
| Signal integrity | None | scikit-rf (S-params, BSD), ngspice transmission lines, openEMS for field solve (build from source; hard on mac) | pip scikit-rf | BSD | Yes | L | 2 | Model chooses termination by assertion. Limit to rule-of-thumb checks (length vs rise time) + ngspice t-line; full-wave is expert territory, defer |
| Battery / pack design | None | Own pack calc (S/P, C-rate, voltage sag, thermal rise, cell DB); PyBaMM for cell cycling (BSD, pip, heavy) | pip pybamm | BSD | Yes | M | 3 | Model invents cell specs. Harness owns the cell DB; safety (BMS, thermal runaway, UN38.3) = certification pointer only |
| Wiring harness | None | WireViz (YAML -> harness drawing/BOM, GPL-3; v), own ampacity/voltage-drop tables (ISO 6722, AWG) | pip wireviz (graphviz via brew) | GPL-3 | Yes | S-M | 3 | Model picks too-small gauge. Harness computes drop and temperature rise from spec current and length |

### 1c. Robotics, simulation and project-level

| Sub-domain | Now | Tool to add | Install | Lic | CLI | Eff | Val | Integrity risk and owned check |
|---|---|---|---|---|---|---|---|---|
| URDF, kinematics, ROS | None (gear sweep is the only kinematic check) | yourdfpy (MIT) / urdf parser, Pinocchio (BSD) or roboticstoolbox-python (MIT) for FK/IK/reach/Jacobian/payload torque (static); ROS 2 not native on macOS (RoboStack/conda or Docker) so treat ROS as export format only | pip yourdfpy, roboticstoolbox-python; pinocchio via pip `pin` (v) | MIT / BSD | Yes | M | 5 | Model fabricates inertias/limits. Harness computes inertia from CAD mass properties (`cad` has density), reach and static joint torque itself; ROS launch = file generation, not verified |
| Motion simulation | Spur-gear sweep only | MuJoCo (Apache-2.0, pip, headless) or PyBullet (zlib, pip) | pip mujoco | Apache-2.0 | Yes | M | 5 | Model tunes sim parameters (friction, gains, timestep) until it works. Harness fixes sim parameters in spec, fixed seed/horizon, reports robustness over perturbed parameters (e.g. +/-20% mass/friction). Sim-to-real gap is unsolved: label SIMULATED |
| BOM costing and sourcing | None | KiCad BOM + curated price CSV; JLCPCB parts library CSV (public); Nexar/Octopart or DigiKey API (needs API key, rate-limited, ToS) | pip requests | n/a | Yes | M | 5 | Model invents prices/stock. Harness fetches or reads dated snapshot; every price carries source+date; offline snapshot is acceptable. Never gate on live price |
| Cert pointers (CE/FCC/UL/RoHS/IEC 62368, ISO 12100, IP rating) | None | Curated text knowledge file + `manual_checks` generator keyed on product class | none | n/a | n/a | S | 3 | Model claims "compliant". Harness never marks compliance; emits checklist + test-lab pointer, status always "not verified" |
| Cross-discipline propagation | None | Project graph with typed interfaces (board outline -> enclosure cutouts, motor mass -> arm load case) | n/a | n/a | n/a | L | 5 | Interface owned by harness; a change hash invalidates dependent ledger entries (extends existing hash-stamp rule). Research-grade risk |

## 2. Prioritised build order (top 12)

Ordering = value / effort, with dependencies (earlier items unlock later ones). Each item follows the pattern: metrics added to
`spec.py` METRICS; a tool in `src/oresme/tools/`; GATE/ADVICE rules in `rules.py`; a lab task with a baseline from a
professional or standard reference, verified with control designs (wrong must fail, right must pass), as in `lab/PROTOCOL.md`.

1. **Standards parts and fits library (fasteners, threads, bearings, ISO 286 fits).** Wrap bd_warehouse and add curated tables
   (ISO 273 clearance holes, ISO 262 tap drills, ISO 286 IT/deviation). Metrics: `hole_fit_class_ok`, `fastener_clearance_ok`,
   `thread_engagement_mm`, `fit_min_clearance_um`, `fit_max_clearance_um`. Rule: gate when spec names a fit/standard and the
   measured hole/shaft is outside the band; advice for non-standard hole sizes. Lab task: "press-fit bearing 6204 on 20 mm
   shaft, H7/k6 plus M5 flange screws"; baseline = the same assembly from a machinery's-handbook / bearing catalogue with
   nominal and limit sizes. Integrity: designation in the spec, parts only from library.
2. **Tolerance stack-up (worst-case, RSS, Monte-Carlo).** Own numpy tool; the loop and process capability are given by the spec
   as a chain of (nominal, tol) links. Metrics: `stack_gap_min_mm`, `stack_gap_max_mm`, `stack_gap_3sigma_pass_pct`. Rule: gate
   `stack_gap_min_mm >= spec limit`. Lab task: "gearbox shaft with 3 spacers, end-play 0.05-0.20 mm"; baseline = textbook
   worst-case stack (Fischer / Bralla) solution. Integrity: harness extracts nominals from the CAD where possible, not from
   model prose.
3. **Motor + gearbox sizing.** `calc` module plus curated DB of ~30 public motors/gearheads (maxon/Nanotec-style datasheet
   values entered by hand with citation). Metrics: `peak_torque_margin`, `rms_torque_margin`, `speed_margin`, `thermal_margin`,
   `reflected_inertia_ratio`. Rule: gate margin >= 1.0 on spec-fixed duty cycle. Lab task: "2-axis pan-tilt with 1 kg camera,
   0.5 s move"; baseline = manufacturer selection-guide method. Integrity: DB-only parts.
4. **Mass properties to inertia + MuJoCo motion check.** Use `cad` density to emit URDF/MJCF with true inertia; run a
   harness-fixed trajectory. Metrics: `sim_tracking_error`, `sim_peak_joint_torque`, `sim_tip_over`, with parameter-perturbation
   pass rate `sim_robust_pass_pct`. Rule: gate robust pass >= 90% on N perturbed runs. Lab task: "2-link arm reaches 3 targets
   with 0.5 kg payload"; baseline = analytic Lagrange torque. Integrity: sim params in spec; seeds fixed.
5. **Modal / vibration + buckling analytic.** Add eigen solver to `fea.py` (same mesh path), validated vs cantilever
   formula as the existing beam validation. Metrics: `f1_hz@LC`, `f2_hz@LC`, `euler_buckling_factor`. Rule: gate
   `f1_hz >= spec` (avoid resonance with known excitation); convergence between meshes like V-FEA-1. Lab task: "bracket
   first mode >= 400 Hz, mass <= 30 g"; baseline = hand-built Euler-Bernoulli plus a finer-mesh hidden check.
6. **Thermal: conduction + heatsink + PCB trace rise.** scikit-fem heat solve plus correlations. Metrics: `tj_c`, `t_max_c`,
   `thermal_margin_k`, `trace_rise_c`. Rule: gate `t_max_c <= limit` at spec ambient and power; label natural convection
   result SIMULATED with +/-30% band and require margin. Lab task: "TO-220 regulator dissipating 3 W at 40 C ambient";
   baseline = manufacturer heatsink Rth catalogue (Aavid/Wakefield-style) calculation. Integrity: ambient/h fixed.
7. **PCB fab-DFM profile and impedance.** Fab rule files (`.kicad_dru`) for JLCPCB/PCBWay; stackup-based microstrip impedance;
   Gerber re-read check (gerbonara) that exported files match design. Metrics: `fab_drc_violations`, `z0_ohm`, `z0_error_pct`,
   `gerber_roundtrip_ok`. Rule: gate `fab_drc_violations == 0` (conditional, like E-PCB-1) and Z0 within +/-10% for flagged
   nets. Lab task: "USB 2.0 90 ohm differential pair on 4-layer JLC stackup"; baseline = Saturn PCB / fab calculator values.
   Integrity: harness-owned rule file; model never edits it.
8. **Op-amp/regulator realism: noise, phase margin, real models, Monte-Carlo.** ngspice `.noise`, loop-gain probe, whitelisted
   vendor macromodels, tolerance sweeps. Metrics: `phase_margin_deg`, `noise_uvrms`, `mc_pass_pct`, `nonideal_models_ok`. Rule:
   gate PM >= 45 deg and `mc_pass_pct >= 95` where spec fixes tolerances. Lab task: "LDO 3.3 V, 500 mA, PSRR >= 40 dB at
   1 kHz"; baseline = datasheet typical-application circuit.
9. **Buck/boost converter design.** Equation-based sizing (inductor, Cout, ripple, efficiency, loss budget) cross-checked with
   ngspice transient (steady-state ripple, startup). Metrics: `ripple_mv`, `efficiency_pct_est` (ASSUMED unless simulated with
   parasitics), `inductor_sat_margin`. Rule: gate ripple and saturation margin; efficiency advice only. Lab task: "12 V to
   5 V, 2 A buck"; baseline = TI WEBENCH / datasheet reference design values.
10. **BOM + sourcing snapshot + harness (wire) check.** KiCad BOM -> dated price/stock snapshot (JLCPCB CSV first, API later);
    wire ampacity and voltage-drop tables. Metrics: `bom_cost_usd`, `bom_unavailable_parts`, `wire_drop_pct`, `wire_temp_rise_c`.
    Rule: gate `bom_unavailable_parts == 0` at snapshot date; cost is a target, not gated by default. Lab task: "sensor board
    < $8 at qty 100 with all LCSC-stocked parts"; baseline = the reference design's published BOM.
11. **Firmware build + simulate.** PlatformIO build with warnings-as-errors, cppcheck, Renode/QEMU run against a
    harness-owned test script (UART/GPIO stimulus). Metrics: `fw_build_ok`, `fw_static_warnings`, `fw_tests_passed`,
    `fw_test_count`. Rule: gate build_ok and pass count == spec's test count; the model cannot add or remove tests. Lab task:
    "debounced button + blink at 2 Hz on RP2040 under Renode"; baseline = Arduino/Pico SDK example behaviour. Be honest that
    this verifies logic only, not timing on silicon, interrupts under load or peripherals Renode does not model.
12. **Sheet metal + injection-mould + CNC DFM bundle.** Own geometry analyses on the final STEP (unfold, draft/undercut with
    pull-direction search, tool-reach). Metrics: `bend_ok`, `min_bend_radius_ratio`, `flat_pattern_valid`, `min_draft_deg`,
    `undercut_area_mm2`, `internal_corner_radius_min_mm`, `tool_reach_ok`. Rule: gates bound to the process declared in the
    spec (as `process_for` does for FDM/resin in `rules.py`). Lab task: "1.5 mm aluminium bracket with four bends"; baseline
    = SendCutSend / Protolabs published DFM guidelines. Integrity: process and tooling in spec.

Deferred, with reasons: CFD (OpenFOAM weight, validation burden, no sudo-free native Mac); full-wave EM / SI (openEMS build);
true GD&T inspection; composites beyond CLT; certification beyond pointers; ROS runtime verification; ROADMAP item 5
(cross-discipline propagation) should start after items 1-4 give it typed interfaces to propagate.

## 3. Interop matrix

Rule of thumb: neutral, open formats are first class; proprietary native files are NOT readable headless and should be handled
through the vendor's own export. Never pretend otherwise in the UI.

| Domain | Import (what we can honestly read) | Export (what we can write) | Notes and hard parts |
|---|---|---|---|
| 3D CAD (Fusion 360, SolidWorks, Inventor, Onshape, FreeCAD) | STEP AP203/214/242 (build123d/OCC), IGES, BREP, STL/3MF mesh; FreeCAD `.FCStd` (zip, via FreeCADCmd) | STEP, IGES, 3MF, DXF outline, SVG, glTF, BREP (already `_export_worker.py`) | `.f3d`, `.sldprt`, `.ipt` are closed: user exports STEP. Onshape has a REST API (key required) for STEP in/out. Feature tree / parametrics / PMI (GD&T) do NOT survive STEP; say so. Assemblies lose mates |
| 2D / drawings | DXF (ezdxf, MIT), SVG | DXF, SVG, PDF (via FreeCAD TechDraw, v) | DWG needs the ODA converter (proprietary); skip |
| Sheet metal / laser | DXF flat pattern | DXF with bend lines on a layer | Vendors differ in layer conventions |
| 3D printing | STL, 3MF, STEP | 3MF, STL; G-code from PrusaSlicer headless (`slicer.py`); read G-code back (`parse_gcode`) | Printer profiles in `tools/print_profiles`. Klipper/Marlin dialects differ; verify with slicer config, not model |
| CNC | STEP, DXF | G-code via FreeCAD CAM post-processors or CAMotics (GPL) / own simple 2.5D (v) | CAM verification (collisions, gouges, tool wear, feeds/speeds) is a real gap; only simulated stock removal is realistic. Machine controller dialect (Fanuc/Haas/GRBL/LinuxCNC) is user-specific |
| Schematic / PCB: KiCad | `.kicad_sch`, `.kicad_pcb` (s-expr, already parsed in `sexpr.py`) | Same, Gerber RS-274X, Excellon, pos, BOM (`pcb.export_manufacturing`); IPC-2581 and ODB++ via kicad-cli (v) | First-class target; keep as the interchange hub |
| Altium | `.PcbDoc/.SchDoc` are proprietary OLE; KiCad can import them (v) so route via kicad-cli/pcbnew import; or ask user for Gerber/ODB++/IPC-2581 | Not natively; give KiCad project + Gerbers + STEP of board | Round-trip losses (rules, constraints, variants). Do not promise lossless |
| Eagle / Fusion Electronics | `.sch/.brd` are XML; KiCad import handles them | Via KiCad project or Gerbers | Eagle is deprecated in favour of Fusion Electronics (cloud); `.f3z` is closed |
| LTspice | `.asc` schematic and `.net/.cir` netlist; ngspice reads most R/C/L/V/I/D/Q/M lines; LT-specific behavioural models and `.subckt` encrypted libs do not run | ngspice netlists (`circuit.spice_netlist`) are LTspice-compatible for basics | Model parity is the real problem: results can differ for switching converters |
| Gerber / ODB++ | Gerber RS-274X + Excellon (gerbonara, v) | Gerber/drill (already), ODB++/IPC-2581 via KiCad | Use Gerber re-import as a harness check that exported files equal the design |
| Robotics | URDF (yourdfpy, v), SDF, MJCF (MuJoCo), STL/DAE meshes | URDF (meshes from STEP via STL), MJCF; ROS 2 package scaffolding (files only) | URDF cannot express closed loops or all joints MuJoCo/SDF can; ROS runtime not verified. SDF/Gazebo requires Gazebo (poor Mac support) |
| Firmware | PlatformIO projects, Arduino sketches, ELF/HEX | Same | MCU-specific; hardware-in-loop out of scope |
| BOM / sourcing | KiCad BOM CSV, JLCPCB/LCSC CSV | CSV/XLSX, JLC BOM+CPL files | Prices volatile; always date-stamp |
| Analysis | gmsh `.msh`, VTK (existing FEA path) | VTK/PNG preview (`preview.py`) | CalculiX `.inp` export would let users move to a bigger solver |

## 4. Honest list of hard / unsolved items

- True 3D contact, bolted joint stiffness and preload, plasticity, snap-fit stress: need a nonlinear solver (CalculiX
  `ccx`, GPL, brew availability and build must be checked (v); CLI-friendly) and is a large validation effort. Highest-value
  FEA upgrade after items 5-6.
- GD&T inspection of CAD and stack-ups with form/orientation controls: no good open implementation.
- EMC/EMI pass-fail, thermal runaway, regulatory compliance: cannot be computed; pointer lists only.
- Cross-vendor native-file fidelity (SolidWorks, Fusion, Altium): impossible headless; interchange via STEP/Gerber/IPC-2581.
- Real-world manufacturing outcome (print quality, mould flow, weld distortion): heuristics only; keep ASSUMED label.
- The oldest risk stays the same: a model that "passes" by changing what is measured. Every addition must ship with a control
  pair (a known-bad design that fails and a known-good one that passes), as the existing lab does, and with the spec rather
  than the model fixing the stimulus, standard and tolerance.
