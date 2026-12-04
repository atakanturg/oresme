"""Tools the design agent may call. Each returns text for the model; measurements go to the ledger only here."""
from __future__ import annotations

import json
from pathlib import Path

from oresme.calc import core as calc_core
from oresme.calc import machine as calc_machine
from oresme.calc.core import Q
from oresme.harness.history import ProjectHistory
from oresme.harness.requirements import Evidence
from oresme.harness.tune import tune as tune_solver
from oresme.harness.validation import Measurement, validate
from oresme.tools.cad import CadError, run_cad_script
from oresme.tools.dfm import dfm_measurements
from oresme.tools.fea import FeaError, Load, Region, load_parts, run_static

from oresme.harness.rules import active_requirements, advisories

from oresme.harness.rules import process_for
from oresme.tools import print3d
from oresme.harness.rules import MFG_PROCESSES, mfg_process

from .analysis import buckling_measurements, fea_measurements, lc_regions, modal_measurements, thermal_measurements
from .state import DesignState

GEOMETRY_METRICS = {"volume_mm3", "mass_g", "bbox_x_mm", "bbox_y_mm", "bbox_z_mm", "solid_count", "is_valid",
                    "hole_count", "min_hole_diameter_mm", "max_hole_diameter_mm"}
CALC_FUNCS = {n: getattr(calc_core, n) for n in (
    "rect_second_moment", "cantilever_tip_deflection", "simply_supported_center_deflection", "bending_stress",
    "factor_of_safety", "pin_shear_stress", "led_resistor", "divider_output", "rc_cutoff",
    "holding_torque_required", "temperature_rise", "fin_heat_dissipation", "euler_buckling_load")}
CALC_FUNCS.update({n: getattr(calc_machine, n) for n in calc_machine.CALC_NAMES})   # machine elements: each result carries a textbook/standard source

DOC = """Tools (reply with exactly ONE per turn, as a ```tool JSON block: {"tool": NAME, "args": {...}}):
- set_design {script, params}: store the parametric build123d script. The script sees a dict P of your named
  parameters (e.g. P["wall"]), must `from build123d import *`, use mm, and assign the final Shape to `result`.
- build {}: run the script; measures geometry (volume, mass in the project material, bbox, holes, validity) and
  manufacturability (min wall, overhang). Always needed after set_design.
- tune {param, lo, hi, metric, target, tol}: DETERMINISTIC solver. Finds the value of parameter `param` in
  [lo,hi] so that a geometry metric (e.g. mass_g) OR an FEA metric (e.g. deflection_mm@LC1) equals target.
  Use this to hit mass/size/stiffness/stress targets instead of guessing. Tune is monotonic-1D; after it, call build and fea.
- fea {load_case}: linear-elastic FEA of the built part for a harness-defined load case. You cannot
  change load cases or the mesh size (both fixed by the spec). Reports deflection, stress, safety factor and a mesh-convergence check.
- modal {case} / buckle {case} / thermal {case}: natural frequencies (case = a spec modal case), linear buckling factor (case = a spec
  buckling load case) and steady thermal conduction+convection (case = a spec thermal case) of the built part. Cases, supports, h, ambient,
  power and mesh are fixed by the spec; results are SIMULATED under ideal supports / constant h / no radiation, with a mesh-convergence check.
- calc {function, args}: unit-safe engineering calculation, args like {"F":"10 N","L":"100 mm"}. Informational:
  use it to size parameters; it does not count toward requirements. Functions: """ + ", ".join(sorted(CALC_FUNCS)) + """
- machine_check {case, design}: textbook machine-element check (springs, bolts, bearings, shafts, gears, beams, columns, press fits) for a spec machine case.
  Loads, sizes, grades and required speeds are FIXED by the spec case (they override your inputs); you only supply design choices in `design` (mm / N / MPa),
  e.g. spring {"wire_d_mm","coil_d_mm","n_active","free_length_mm"}, bolt {"grip_mm","torque_nm","engagement_mm"}, bearing {"designation":"6204"} or {"C_N"},
  shaft {"d_mm","feature","r_mm"}, gear {"module_mm","z1","z2","face_width_mm","HB"}, beam/column {"section":"rect|round|tube|rect_tube|ibeam|channel|extrusion_2020","dims_mm":{...}}.
  Records spring/bolt/bearing/shaft/gear/beam metrics @CASE (calculated, e.g. safety_factor_spring, bolt_sf_separation, bearing_l10_h, shaft_sf, gear_bending_sf); the reply lists
  every assumption and source standard. `calc` also exposes the raw formulas (wahl_factor, bolt_joint, bearing_life, agma_bending_stress, ...), informational only.
- print_check {}: 3D-print analysis of the built part (FDM/resin): watertight mesh, overhang/support fraction, longest bridge (mm), bed contact,
  thin features/gaps, warp risk (assumed), and the best build orientation of 6 axis + flat-face candidates. `build` already runs it for printable
  materials; call it for the full report. Metrics: support_fraction, longest_bridge_mm, bed_contact_area_mm2, mesh_watertight, min_feature_mm,
  printable_orientation_ok, asmodeled_* (printing in your modeled Z-up pose). Fix bridges/overhangs in the CAD (chamfer to 45 deg, arch, split).
- mfg_check {}: manufacturing (DFM) analysis of the built part for the spec's process (cnc 3-axis / sheet_metal / injection_mold / cast; `build` already runs it
  and records the metrics): tool-access fraction, setups, min internal radius, pocket/drill depth ratios (cnc); bend radius vs thickness, hole-to-edge/bend,
  flat length (sheet); draft, undercuts, wall and rib ratios (mold/cast). Geometry values are calculated; time/cost and K-factor lengths are ASSUMED. Fix what it flags in the CAD.
- flat_pattern {}: sheet metal only. Unfolds the built constant-thickness sheet (cylindrical bends; L/U/Z/hat brackets) to a flat pattern: size, bends, hole distances;
  `oresme export` writes flat_pattern.dxf. Reports honestly when the part cannot be unfolded (non-sheet, cones, hems).
- orient {}: ranked build orientations (support, bed contact, height, layer lines vs the load case) and the chosen one. ASSEMBLIES (>1 solid) are print-analysed PER SOLID, each in its own best orientation (parts print separately; aggregates are conservative: worst part for watertight/bed contact, max bridge); orient lists one line per part.
- slice {layer_height, infill}: REAL slicer run (PrusaSlicer) on the chosen orientation -> print_time_min, filament_g, layer_count (simulated
  evidence). Without an installed slicer only labelled estimates exist, which never satisfy a requirement. e.g. {"layer_height":0.2,"infill":0.15}
- fit {nominal, fit}: ISO 286 limits and fits (hole basis H; shafts e,f,g,h,k,m,n,p,s; IT5-12), e.g. {"nominal":25,"fit":"H7/g6"}. Records
  fit_min_clearance_mm / fit_max_clearance_mm (calculated; negative = interference). If the spec fixes a fit, the spec's fit is used.
- stackup {dims, limit_lo, limit_hi}: 1-D tolerance stack-up; dims = [{"name","nominal","tol","sign"}] (sign +1/-1). Records stack_wc_min/max (worst case),
  stack_rss_3sigma_lo/hi and stack_pct_out (seeded Monte-Carlo). If the spec fixes the dimension list, the spec's list and limits are used, not yours.
- size_motor {case, motor?, ratio?}: motor/actuator sizing for a spec actuator case (load mass, speed, accel and drive are fixed by the spec) on a motor
  from the curated DB; `motor` must be in the case's family (omitted: the lightest passing family member is chosen), `ratio` = gearbox ratio (default 1).
  Records motor_torque_margin / motor_speed_margin / motor_thermal_ok @CASE (calculated; margin = available / (required x safety), >= 1 passes).
- set_robot {robot}: store the kinematic chain (links with mass_g+length_mm OR CAD "solid" index of the built STEP; joints with axis/limits/torque_max_nm; tip);
  call build afterwards when links are CAD-derived. robot_check {case}: static gravity joint torque, reach, payload_ok and a MuJoCo hold check for a spec pose
  case (payload/pose/reach fixed by the spec). Records joint_torque_nm / reach_mm / payload_ok @CASE (calculated) and sim_peak_joint_torque_nm /
  tip_deflection_mm @CASE (simulated, rigid links).
- stance_check {com_xy_mm, foot_points_mm, axle_xy_mm?}: records stability_margin_mm (COM to support-polygon edge, <0 tips) and com_offset_mm (COM to axle point) (calculated).
  hand_check {servo_torque_nmm, spool_core_radius_mm, grasp_need_mm:{finger:mm}, fingers_per_servo?, joint_arm_mm?, finger_length_mm?, efficiency?}: records
  fingertip_force_n (calculated, efficiency ASSUMED) and tendon_check_fail (count of tendon-path issues).
- Assemblies and mechanisms: in the script `A` (= oresme.tools.assembly) gives A.mate_flush/mate_concentric/mate_distance/align_axes/pattern_linear/
  pattern_circular/place_on_face (return moved copies) and `A.Assembly()` (.add(label, shape, material=, standard=), .hardware("screw"|"nut"|"bearing", size,
  length, at=(x,y,z), direction="-z"), .compound() -> assign to `result`); export writes BOM.csv and an exploded view. To make parts MOVE declare, in the same script,
  MECH = {"joints":[{"name","type":"revolute|prismatic|gear|belt","parent":label|"world","child":label,"axis":[x,y,z],"origin":[x,y,z] (world, as modelled),
  "range":[lo,hi] (deg|mm), "ratio" or "teeth":[z_driver,z_driven] for gear/belt (+ "of": driver joint)}], "drive":{"joint":name},
  "loops":[{"a":label,"b":label,"point":[x,y,z]}] (closure pin of a four-bar/slider-crank, closed in the modelled pose), "rigid":{hardware label: link label}}.
  Labels are your Compound's solid labels; the modelled pose is joint value 0. build validates MECH.
- Assembly intelligence (same `A`): MATES instead of coordinates: asm.ground(label); asm.concentric(asm.cyl(label,r=,hole=), asm.cyl(...)), asm.coincident/flush(asm.plane(label,"+z"), asm.plane(...), offset=),
  asm.parallel, asm.distance, asm.gear(f1,f2,module,z1,z2,internal=) then rep = asm.solve() (SolveReport: free DOF with kind - pure spin / slide / free, redundant vs CONFLICTING mates) and asm.apply(rep) moves
  the parts. asm.detect_mates() proposes coaxial hole/shaft pairs (bolt in hole, bearing on shaft ... with ISO 286 / ISO 273 fit class) and touching faces; asm.accept_mates(c). asm.auto_fasteners(place=True): finds hole
  patterns joining parts and adds ISO 4762 screw (length from stack + thread engagement), ISO 7089 washer, ISO 4032 nut; A.select_fastener(clamp_mm, hole_d=, tapped_depth=) is the pure calculator.
  asm.plan_assembly(): disassembly path planning (straight translations; boolean/voxel interference) -> assembly order, TRAPPED parts, fastener types/tools, orientation changes, ASSEMBLY.md
  (asm.write_assembly_md(path)) and explode vectors (asm.exploded() then uses them). Metrics (trapped_parts, assembly_steps, assembly_orientation_changes, assembly_fastener_types, mate_dof_unconstrained ...) come from
  A.assembly_metrics(asm); they are calculated geometry facts, not a substitute for a real assembler's judgement of screwing/snap motions.
- mechanism_check {case}: HARNESS-RUN motion sweep of your MECH for a spec motion case (joint, required range, steps, tolerances are fixed by the spec):
  drives the joint through its range moving child solids rigidly, measures pairwise interference/gap at every step and records motion_max_interference_mm3,
  motion_min_gap_mm, achieved_range (largest contiguous range from the start pose with no interference and within your declared joint limits), motion_envelope_x/y/z_mm,
  tip_travel_mm, and for loop mechanisms output_angle_range_deg, min_transmission_angle_deg, mechanical_advantage_min, singularity_flag; for gear joints gear_ratio
  (+ output speed/torque if the case gives drive values); MuJoCo peak torque / time-to-move if the case asks. All @CASE. Rebuild after any design change; stale results never count.
- set_frame {frame}: store a STRUCTURAL FRAME as the design (extrusion 2020/2040/3030/4040 T-slot, SHS<b>x<t>, RHS<h>x<w>x<t>, CHS<d>x<t>, L<a>x<b>x<t>, FB<b>x<t>, IPE/HEA, or a
  custom section dict {A,Iy,Iz,J,w,h}). {"nodes":{"A":[x,y,z],..},"members":[{"id","a","b","profile","roll"?,"ends"?:["rigid|pinned|bracket",..]}],"joint_default":"rigid|pinned|bracket",
  "joints":{node:"pinned"}, "style":"butt|mitre", "shear":false}. Members run node-to-node; a bracket joint = corner bracket with an ASSUMED rotational stiffness (through member continuous).
  Loads, supports and limits belong to the spec (FrameCase) and cannot be in the frame. Split a member where another one joins it. build then makes real solids (trimmed members, brackets,
  T-nuts, screws), BOM.csv and cut_list.csv. A frame may also be embedded in a CAD script: `from oresme.tools.frames import frame_solid`; result = frame_solid(FRAME_DICT).
- frame_check {case}: HARNESS-RUN 3-D beam-element analysis of your frame for a spec frame case (supports, loads, self weight, buckling length factor fixed by the spec): records
  frame_max_deflection_mm, frame_max_stress_mpa, frame_sf (yield / stress, axial+bending), frame_buckling_factor (Euler/Johnson per column), frame_first_mode_hz @CASE and
  frame_mass_g, member_count (simulated on catalogue section properties that are typical/assumed). Solves in milliseconds; iterate on the profile and layout freely.
- part {kind, size}: standard hardware dimensions (kind: screw, clearance, tap_drill, nut, heat_set, bearing, gt2, nema; size e.g. "M3", "608", 20).
  No ledger write. In CAD scripts `from oresme.tools.standard_parts import screw, nut, bearing` give real hardware solids.
- set_materials {mapping}: assign materials to labelled solids, e.g. {"lid": "PETG"}. ONLY allowed where the spec lists candidates
  (agent_chooses_material); spec-fixed parts cannot be changed. The design must be rebuilt afterwards (mass, COM, inertia, FEA, thermal use the per-part materials).
- compare_materials {candidates, load_case, thermal_case}: MEASURED comparison table of candidate materials applied to the current build (mass, stiffness,
  isotropic and printed safety factor, peak temperature and margin, print feasibility; cost is an ASSUMED estimate). Records nothing in the ledger.
- detail_check {}: DETAIL / REALISM check of the built design (a quality HEURISTIC, never a correctness claim): detail_score 0-100 (distinct parts, faces,
  fillets/chamfers, holes, materials, non-slab parts), which parts are SLABS (plain boxes with <= 6 faces) and, for a known object class (robot arm, lamp, gripper,
  gearbox, enclosure, ...), WHICH expected components are missing (checklist matched by solid label). A real product has housings, fasteners, fillets, cable routes and
  mounting features: label every solid with what it is and shape it. When the spec turns the detail gate on, detail_score / part count / components are required.
- ask_user {question, default, why}: ask the human ONE design-changing question (only when the answer would materially change the design and the brief does not
  already settle it). Always give a sensible default; if nobody can answer, the default is returned and you must record it as an assumption.
- concept {criteria, alternatives, chosen, innovation, override_reason?}: (playbook specs) record the CONCEPT MATRIX before any design-writing tool: criteria [{"name","weight"}]; alternatives
  [{"name","summary","scores":{criterion:0-10},"calc":{"expr","inputs":{...}},"rejected_reason"}] (>=3, each hand-calc backed); chosen; innovation {"contradiction","principle","prior_art":[lab/references name|"ext:src"],"simpler"}.
- backer {id, expr, inputs, metric, tol_pct?}: (playbook specs) independent first-principles hand calculation for a required backer id vs a current model/sim metric; disagreement downgrades that metric to assumed.
- weakest {}: (playbook specs) ranked weakest-link report (lowest margin, least evidenced, most complex joint); finish needs an iteration aimed at it unless diminishing returns.
- status {}: show requirements, current measurements and what is stale.
- finish {}: ask the harness to verify. The harness, not you, decides if requirements are met."""


class BaseBox:
    ask_fn = None   # optional callable(str)->str set by run_agent(ask_user=...); None = no human available

    def __init__(self, st: DesignState, history: ProjectHistory):
        self.st, self.hist = st, history

    def t_verify(self) -> str:
        """Execute the fixed spec's checks, preserving the ordinary delivery gate."""
        from .verification import verify
        return verify(self)

    def t_ask_user(self, question: str, default: str = "", why: str = "") -> str:
        if not default:
            return "error: ask_user needs a sensible default"
        if self.ask_fn is None:
            return f"no user available; assume the default and record it as an assumption: {default}"
        a = (self.ask_fn(f"{question}\n  why: {why}\n  default: {default}  [Enter = accept] > ") or "").strip()
        return f"user answered: {a}" if a and a.lower() not in ("y", "yes") else f"user accepted the default: {default}"

    # ---- approach playbook (harness/playbook.py): artifacts the finish gate reads ----
    def t_concept(self, criteria: list, alternatives: list, chosen: str, innovation: dict, override_reason: str = "") -> str:
        from oresme.harness import playbook as pb
        self.st.concept = dict(criteria=criteria, alternatives=alternatives, chosen=chosen, innovation=innovation, override_reason=override_reason)
        d = pb.concept_defects(self.st.concept)
        return "concept matrix valid; design-writing tools unlocked." if not d else "concept matrix NOT valid yet: " + "; ".join(d)

    def t_backer(self, id: str, expr: str, inputs: dict, metric: str, tol_pct: float = 15.0) -> str:
        from oresme.harness import playbook as pb
        return pb.record_backer(self.st, id, expr, inputs, metric, tol_pct)

    def t_weakest(self) -> str:
        from oresme.harness import playbook as pb
        w = pb.weakest_link(self.st)
        return pb.render_weakest(w) + "\n" + pb.log_weakest(self.st, w) + (("\n" + h) if (h := pb.unmeasured_hint(self.st)) else "")

    def _pb(self, reqs, ms):
        if getattr(self.st.spec, "playbook", None):
            from oresme.harness import playbook as pb
            return pb.extras(self.st, reqs, ms)
        return reqs, ms

    def call(self, name: str, args: dict) -> str:
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            return f"error: unknown tool {name!r}"
        if getattr(self.st.spec, "playbook", None):
            from oresme.harness.playbook import concept_gate_message
            if (msg := concept_gate_message(self.st, name)):
                return msg
        try:
            out = fn(**args)
        except TypeError as e:
            out = f"error: bad arguments: {e}"
        except Exception as e:  # tool failures are information for the agent, never crashes
            out = f"error: {type(e).__name__}: {e}"
        self.hist.record("tool", name=name, args={k: (v if len(str(v)) < 400 else str(v)[:400] + "...") for k, v in args.items()},
                         result=out[:1500])
        return out[:3500]

    # ---- design ----

    def t_calc(self, function: str, args: dict) -> str:
        fn = CALC_FUNCS.get(function)
        if fn is None:
            return f"error: unknown function; have {sorted(CALC_FUNCS)}"
        kw = {k: self._calc_arg(v) for k, v in args.items()}
        r = fn(**kw)
        ex = {k: v for k, v in (getattr(r, "extra", None) or {}).items() if v is not None and not isinstance(v, bool)}
        exs = ("\nalso: " + ", ".join(f"{k}={v:.4g~P}" if hasattr(v, "units") else f"{k}={v:.4g}" if isinstance(v, (int, float)) else f"{k}={v}" for k, v in ex.items())) if ex else ""
        return f"{r}{exs}\nassumptions: {'; '.join(r.assumptions)}"

    @staticmethod
    def _calc_arg(v):
        """'10 mm' -> Quantity; '8.8' -> 8.8; 'music' / 'H7/p6' stay strings; lists convert elementwise."""
        if isinstance(v, (list, tuple)):
            return [BaseBox._calc_arg(x) for x in v]
        if not isinstance(v, str):
            return v
        try:
            q = Q(v)
        except Exception:
            return v
        return float(q.magnitude) if q.dimensionless else q

    # ---- verification ----
    def _all_requirements(self):
        have = {m.metric for m in self.st.current_measurements()}
        return active_requirements(self.st.spec, have)

    def _report(self):
        return validate(*self._pb(self._all_requirements(), self.st.current_measurements()))

    def t_status(self) -> str:
        rep = self._report()
        stale = self.st.stale_keys()
        s = rep.render()
        if stale:
            s += f"\nstale (from an earlier design, ignored): {stale}"
        return s

    def _visual_gate(self) -> dict | None:
        """Advisory-to-blocking appearance tier (tools/visual_review.py). Only classes with a proportion canon can block; errors never block."""
        import os
        mode = os.environ.get("ORESME_VISUAL_GATE", "block")
        if mode == "off" or not self.st.step or not Path(self.st.step).is_file():
            return None
        try:
            from oresme.tools.visual_review import render_text, review
            r = review(self.st.step, Path(self.st.step).parent)
            if mode == "advisory" and r["gate"] == "block":
                r["gate"] = "advisory"
            return {"gate": r["gate"], "text": render_text(r), "report": r}
        except Exception:
            return None

    def t_finish(self) -> str:
        rep = self._report()
        vis = self._visual_gate() if rep.all_pass else None
        if vis and vis["gate"] == "block":
            return ("NOT VERIFIED: appearance/proportion canon violated (human-likeness check, not a safety check). Fix the geometry and rebuild; "
                    "set ORESME_VISUAL_GATE=advisory to waive.\n" + vis["text"])
        if rep.all_pass:
            self.st.delivered = True
            self.st.delivered_hash = self.st.design_hash()
            adv = advisories(self.st.spec, self.st.current_measurements(), self.st.materials_used())
            return ("VERIFIED: all requirements and hard process rules met by measurements of the current design.\n"
                    + rep.render() + ("\n" + "\n".join(adv) if adv else "") + ("\n" + vis["text"] if vis and vis["gate"] != "pass" else ""))
        return "NOT VERIFIED. Unmet requirements:\n" + "\n".join(
            f"- {f.requirement.id} {f.requirement.text}: {f.status}"
            + (f" (measured {f.measurement.value:.5g})" if f.measurement else " (no current measurement; run the needed tool)")
            for f in rep.failures()) + self._pcb_fix_text() + self._unmeasured_nudge()

    def _pcb_fix_text(self) -> str:
        fx = getattr(self.st, "pcb_fixes", None)
        return ("\nPCB fixes needed (re-run layout after changing the circuit/params):\n- " + "\n- ".join(fx[:12])) if fx else ""

    def _unmeasured_nudge(self) -> str:
        if not getattr(self.st.spec, "playbook", None):
            return ""
        from oresme.harness.playbook import unmeasured_hint
        h = unmeasured_hint(self.st)
        return ("\n" + h) if h else ""



class Toolbox(BaseBox):
    def t_set_design(self, script: str, params: dict | None = None) -> str:
        self.st.script, self.st.params = script, {k: float(v) for k, v in (params or {}).items()}
        return f"design stored (hash {self.st.design_hash()}); previous measurements are now stale. Call build."

    def _build(self, params: dict, workdir: Path):
        script, pd = self.st.script, self.st.part_density()
        if self.st.frame:           # frame design: solids from the same description the solver uses (the agent's own script wins if it set one)
            from oresme.tools import frames as fm
            script = script or fm.frame_script(self.st.frame)
            pd = {**fm.part_densities(self.st.frame, self.st.spec.materials), **pd}
        return run_cad_script(script, workdir, self.st.material.density_g_cm3, params=params, motion=self.st.spec.motion,
                              fixtures=self.st.spec.fixtures, part_density=pd, part_color=self.st.part_color())

    def t_build(self) -> str:
        if not (self.st.script or self.st.frame):
            return "error: no design yet; call set_design (or set_frame)"
        self.st.build_n += 1
        wd = self.st.project / f"build{self.st.build_n}"
        try:
            res = self._build(self.st.params, wd)
        except CadError as e:
            return f"CAD script failed:\n{e}"
        self.st.step, self.st.built_hash = res.step_path, self.st.design_hash()
        for m in res.measurements:
            self.st.record(m)
        lines = [f"{m.metric} = {m.value:.5g}" for m in res.measurements]
        try:
            for m in dfm_measurements(res.step_path, features=self.st.spec.features):
                self.st.record(m)
                lines.append(f"{m.metric} = {m.value:.5g}")
        except Exception as e:
            lines.append(f"(manufacturability analysis failed: {e})")
        if getattr(self.st.spec, "probes", None):      # harness-owned requirement-derived geometry probes (tools/probes.py), run on the built STEP
            try:
                from oresme.tools.probes import probe_measurements
                for m in probe_measurements(res.step_path, self.st.spec.probes, self.st.spec.fixtures):
                    self.st.record(m)
                    lines.append(f"{m.metric} = {m.value:.5g}")
            except Exception as e:
                lines.append(f"(geometry probes failed: {e})")
        self.st.mesh = None
        try:
            dl = self._detail_record()
            if dl:
                lines.append(dl)
        except Exception as e:
            lines.append(f"(detail analysis failed: {e})")
        if self.st.spec.service_temp_c is not None:
            parts = load_parts(res.step_path) or [{"label": "design"}]
            names = sorted({self.st.material_for(p["label"]).name for p in parts})
            from oresme.calc.materials import get_material
            lim = min(get_material(n).tmax_c for n in names)
            m = Measurement("material_service_margin_c", lim - self.st.spec.service_temp_c, Evidence.CALCULATED,
                            f"min max-service-temp of {names} ({lim:g} C, handbook, assumed) - spec service temperature {self.st.spec.service_temp_c:g} C")
            self.st.record(m)
            lines.append(f"{m.metric} = {m.value:.5g}")
        if mfg_process(self.st.spec):
            try:
                self._mfg_record()
                lines.append(f"({mfg_process(self.st.spec)} DFM analysis recorded; call mfg_check for details)")
            except Exception as e:
                lines.append(f"(manufacturing analysis failed: {e})")
        if process_for(self.st.spec.material) in ("fdm", "resin") and (self.st.spec.process or "") not in MFG_PROCESSES:
            try:
                self._print_record()
                lines.append("(print analysis recorded; call print_check/orient for details)")
            except Exception as e:
                lines.append(f"(print analysis failed: {e})")
        return f"built (hash {self.st.built_hash}, material {self.st.material.name}):\n" + "\n".join(lines)

    # ---- detail / realism (QUALITY HEURISTIC; tools/detail.py) ----
    def _detail_parts(self):
        import json as _json
        f = self.st.step.with_name("detail.json") if self.st.step else None
        return _json.loads(f.read_text()) if f and f.exists() else []

    def _detail_record(self) -> str:
        """Re-score with the spec's per-part materials, match the object-class checklist by solid label, record detail_* metrics."""
        from oresme.harness.intent import load_defaults
        from oresme.tools import detail as D
        parts = self._detail_parts()
        if not parts:
            return ""
        st = self.st
        n_mat = len({st.material_for(p["label"]).name for p in parts})
        stats = D.score_parts(parts, n_mat)
        stats.pop("detail_breakdown", None)
        objs = list(getattr(st.spec, "detail_objects", []) or [])
        if objs:
            stats.update(D.component_metrics(D.match_components(load_defaults(), objs, parts)))
        for k, v in stats.items():
            st.record(Measurement(k, float(v), Evidence.CALCULATED, "tools/detail.py: deterministic quality HEURISTIC (not a correctness claim)"))
        miss = f", missing components: {int(stats['detail_components_missing'])} (call detail_check)" if objs else " (call detail_check for the breakdown)"
        return f"detail_score = {stats['detail_score']:.1f}/100 (heuristic), slabs {int(stats['detail_slab_count'])}/{len(parts)}{miss}"

    def t_detail_check(self) -> str:
        if (e := self._need_build()):
            return e
        from oresme.harness.intent import load_defaults
        from oresme.tools import detail as D
        parts = self._detail_parts()
        if not parts:
            return "error: no per-part detail data for this build"
        defaults, st = load_defaults(), self.st
        stats = D.score_parts(parts, len({st.material_for(p["label"]).name for p in parts}))
        objs = list(getattr(st.spec, "detail_objects", []) or [])
        comp = D.match_components(defaults, objs, parts) if objs else None
        thr = D.thresholds(defaults, objs) if objs else None
        if getattr(st.spec, "detail_min", None) is not None and thr:
            thr = {**thr, "min_score": st.spec.detail_min, "min_parts": st.spec.detail_min_parts}
        gate = "HARD GATE ON (spec detail_min)" if getattr(st.spec, "detail_min", None) is not None else "advice only"
        return f"[{gate}]\n" + D.render_report(stats, comp, thr, parts)

    # ---- 3D printing ----
    def _mesh(self):
        from oresme.tools.dfm import _mesh_from_step
        if self.st.mesh is None:
            self.st.mesh = _mesh_from_step(self.st.step)
        return self.st.mesh

    def _need_build(self):
        st = self.st
        return None if st.step is not None and st.built_hash == st.design_hash() else "error: design changed since last build; call build first"

    def _print_record(self):
        st = self.st
        if st.print_hash == st.design_hash() and st.print_details:
            return st.print_details["measurements"]
        axes = [a for lc in st.spec.load_cases for a in print3d.load_axes_from_lc(lc)]
        ms, det = print3d.print_measurements(self._mesh(), st.material.name, st.material.density_g_cm3, load_axes=axes,
                                             allow_supports=st.spec.supports_allowed)
        for m in ms:
            st.record(m)
        det["measurements"] = ms
        st.print_details, st.print_hash = det, st.design_hash()
        return ms

    def _mfg_record(self):
        from oresme.tools import mfg
        st = self.st
        c = getattr(self, "_mfg_cache", None)
        if c and c[0] == st.design_hash():
            return c[1], c[2]
        ms, det = mfg.analyze(st.step, mfg_process(st.spec), st.material.name, st.spec.k_factor, st.spec.sheet_thickness_mm)
        for m in ms:
            st.record(m)
        self._mfg_cache = (st.design_hash(), ms, det)
        return ms, det

    def t_mfg_check(self) -> str:
        if (e := self._need_build()):
            return e
        if not mfg_process(self.st.spec):
            return "error: no manufacturing process for this spec (polymer print material and spec.process unset); use print_check"
        from oresme.tools.mfg import render_mfg
        ms, det = self._mfg_record()
        return "\n".join(render_mfg(det, ms))[:3400]

    def t_flat_pattern(self) -> str:
        if (e := self._need_build()):
            return e
        if mfg_process(self.st.spec) != "sheet_metal":
            return "error: flat_pattern applies to process sheet_metal only"
        ms, det = self._mfg_record()
        f = det["flat"]
        if not f["ok"]:
            return f"flat pattern not produced: {f['reason']}"
        keys = ("bend_count", "bend_radius_ratio_min", "flat_length_mm", "flat_width_mm", "sm_hole_edge_ratio_min", "sm_hole_bend_ratio_min", "sm_flange_min_ratio")
        return (f"flat pattern {f['size'][0]:.2f} x {f['size'][1]:.2f} mm, thickness {det['thickness']:.2f}, {f['bends']} bend(s), K {f['k']:.2f} "
                f"({'from spec' if self.st.spec.k_factor else 'ASSUMED'}); oresme export writes flat_pattern.dxf\n"
                + "\n".join(f"{m.metric} = {m.value:.4g} [{m.evidence.value}]" for m in ms if m.metric in keys))

    def t_print_check(self) -> str:
        if (e := self._need_build()):
            return e
        ms = self._print_record()
        d = self.st.print_details
        b = d["orientation"]
        out = [f"{m.metric} = {m.value:.5g}  [{m.evidence.value}]" for m in ms]
        out.append(f"best orientation: {b['label']} (build dir {b['dir']})")
        out += [f"part {q['name']}: {q['orientation']['label']}, support {q['orientation']['support_fraction']*100:.1f}%, bed {q['orientation']['bed_contact_mm2']:.0f} mm2, "
                f"bridge {q['orientation']['longest_bridge_mm']:.1f}, watertight {int(q['watertight'])}" for q in d.get("parts", [])]
        out += [f"WARNING: {w}" for w in d["warnings"]]
        out += [f"hole {h['axis']}-axis {h['d_cad']} mm -> model {h['print_as']} mm" + (f" ({h['note']})" if h["note"] else "") for h in d["hole_guidance"]]
        return "\n".join(out)

    def t_orient(self) -> str:
        if (e := self._need_build()):
            return e
        self._print_record()
        d = self.st.print_details
        if d.get("parts"):
            return ("assembly: every solid is printed separately, each in its own best orientation (aggregates: worst part for bed/watertight, max bridge/height, area-weighted support):\n"
                    + "\n".join(f"- {q['name']}: {q['orientation']['label']} (dir {q['orientation']['dir']}), support {q['orientation']['support_fraction']*100:.1f}%, "
                                 f"bed {q['orientation']['bed_contact_mm2']:.0f} mm2, height {q['orientation']['height_mm']:.1f}, bridge {q['orientation']['longest_bridge_mm']:.1f}" for q in d["parts"]))
        rows = [f"{i+1}. {r['label']}: support {r['support_fraction']*100:.1f}% ({r['support_volume_mm3']:.0f} mm3), bed {r['bed_contact_mm2']:.0f} mm2, "
                f"height {r['height_mm']:.1f}, bridge {r['longest_bridge_mm']:.1f}, load-align {r['layer_load_alignment']:.2f}, score {r['score']:.2f}"
                for i, r in enumerate(d["ranked"][:7])]
        return "ranked build orientations (lower score is better):\n" + "\n".join(rows) + f"\nchosen: {d['orientation']['label']}"

    def t_slice(self, layer_height: float = 0.2, infill: float = 0.15) -> str:
        from oresme.tools import slicer
        if (e := self._need_build()):
            return e
        lh = float(layer_height); inf = float(infill) / (100 if float(infill) > 1 else 1)
        if not 0.05 <= lh <= 0.4 or not 0 <= inf <= 1:
            return "error: layer_height must be 0.05-0.4 mm and infill 0-1 (or percent)"
        self._print_record()
        d, st = self.st.print_details, self.st
        if not slicer.usable_slicer():
            est = print3d.estimate_print(print3d.oriented_for(self._mesh(), d), [0, 0, 1], lh, inf, density=st.material.density_g_cm3, support_vol=d["orientation"]["support_volume_mm3"])
            return (f"no slicer installed (brew install --cask prusaslicer). ESTIMATE only, evidence=assumed, cannot satisfy requirements: "
                    f"{est['time_min']:.0f} min, {est['filament_g']:.1f} g, {est['layers']} layers")
        om = print3d.oriented_for(self._mesh(), d)
        res = slicer.slice_mesh(om, st.project / f"print{st.build_n}", st.material.name, lh, inf, supports=st.spec.supports_allowed)
        if not res["ok"]:
            return f"slice failed: {res.get('error')}"
        for m in slicer.slice_measurements(res["stats"]):
            st.record(m)
        s = res["stats"]
        return (f"sliced (PrusaSlicer, {d['orientation']['label']}, layer {lh}, infill {inf*100:.0f}%) [simulated]:\nprint_time_min = {s['time_min']:.1f}\n"
                f"filament_g = {s['filament_g']:.2f}\nfilament_m = {s['filament_mm']/1000:.2f}\nlayer_count = {s['layers']}\n"
                f"support share of extrusion = {s['support_fraction']*100:.1f}%\nfiles: {', '.join(res['files'].values())}")

    def t_tune(self, param: str, lo: float, hi: float, metric: str, target: float, tol: float,
               mesh_size: float | None = None) -> str:   # ignored: mesh is fixed by the spec
        base, _, lc_id = metric.partition("@")
        if lc_id:
            if base not in ("deflection_mm", "max_von_mises_mpa", "max_displacement_mm"):
                return "error: FEA tune metric must be deflection_mm@LC, max_von_mises_mpa@LC or max_displacement_mm@LC"
            if not any(c.id == lc_id for c in self.st.spec.load_cases):
                return f"error: unknown load case {lc_id!r}"
        elif metric not in GEOMETRY_METRICS:
            return f"error: tune metric must be one of {sorted(GEOMETRY_METRICS)} or an FEA metric like deflection_mm@LC1"
        if param not in self.st.params:
            return f"error: {param!r} is not a parameter; have {sorted(self.st.params)}"
        n = {"i": 0}

        def ev(v: float) -> float:
            n["i"] += 1
            p = {**self.st.params, param: v}
            r = self._build(p, self.st.project / "tune" / f"{param}_{n['i']}")
            if not lc_id:
                return {m.metric: m.value for m in r.measurements}[metric]
            lc = next(c for c in self.st.spec.load_cases if c.id == lc_id)
            fixed, loads = lc_regions(lc)
            mat = self.st.material
            res = run_static(r.step_path, mat.E_mpa, mat.nu, fixed, loads, self.st.spec.fea_mesh_size)
            return {m.metric: m.value for m in res.measurements}[base]

        res = tune_solver(ev, float(lo), float(hi), float(target), float(tol))
        if not res.ok:
            return f"tune failed: {res.message}. evaluations: {[(round(a, 4), None if b is None else round(b, 4)) for a, b in res.evaluations]}"
        self.st.params[param] = res.value
        return (f"{param} = {res.value:.6g} gives {metric} = {res.metric_at_value:.5g} (target {target}, "
                f"{len(res.evaluations)} evaluations). Parameter updated; call build" + (", then fea to record verified values." if lc_id else "."))

    # ---- actuators and robots ----
    def t_size_motor(self, case: str, motor: str | None = None, ratio: float = 1.0) -> str:
        from oresme.tools import actuators as act
        c = next((x for x in self.st.spec.actuator_cases if x.id == case), None)
        if c is None:
            return f"error: unknown actuator case {case!r}; defined by the spec: {[x.id for x in self.st.spec.actuator_cases]}"
        fam = act.family_members(c.motor)
        if not fam:
            return f"error: spec motor {c.motor!r} is not in the DB; families: {sorted({m['family'] for m in act.motors().values()})}"
        ratio = float(ratio)
        if not 1 <= ratio <= 1000:
            return "error: ratio must be 1-1000"
        note = ""
        if motor is not None:
            pick = next((m for m in fam if m["id"].lower() == motor.lower()), None)
            if pick is None:
                return f"error: motor {motor!r} is not in the spec's family {c.motor!r}; choose one of {[m['id'] for m in fam]}"
            runs = [(pick, act.size_load_case(c.load, pick["id"], ratio))]
        else:
            runs = sorted(((m, act.size_load_case(c.load, m["id"], ratio)) for m in fam),
                          key=lambda x: (not x[1].ok, x[0]["mass_kg"] if x[1].ok else -x[1].metrics["motor_torque_margin"]))[:1]
            note = f"\n(no motor given: chose {runs[0][0]['id']} from {[m['id'] for m in fam]})"
        m, s = runs[0]
        for k, v in s.metrics.items():
            self.st.record(Measurement(f"{k}@{case}", v, Evidence.CALCULATED, f"actuators.size_load_case ({m['id']}, ratio {ratio:g}; assumed_typical DB)"))
        return "\n".join(s.lines) + note + "\nassumptions: " + "; ".join(s.assumptions)

    def t_machine_check(self, case: str, design: dict | None = None) -> str:
        from oresme.calc import machine as mach
        from oresme.calc.materials import get_material
        c = next((x for x in getattr(self.st.spec, "machine_cases", []) if x.id == case), None)
        if c is None:
            return f"error: unknown machine case {case!r}; defined by the spec: {[x.id for x in getattr(self.st.spec, 'machine_cases', [])]}"
        if not isinstance(design, dict):
            return f"error: give design inputs for a {c.kind} check: {mach.CHECK_PARAMS[c.kind]}"
        try:
            out = mach.check(c.kind, c.loads, design, get_material(self.st.spec.material))
        except (ValueError, KeyError, TypeError) as e:
            return f"error: {type(e).__name__}: {e}\nneeded: {mach.CHECK_PARAMS[c.kind]}"
        src = "; ".join(out.sources)[:200]
        for k, v in out.metrics.items():
            self.st.record(Measurement(f"{k}@{case}", v, Evidence.CALCULATED, f"machine.check {c.kind}: {src}"))
        fixed = sorted(set(c.loads) & set(design))
        note = f"\n(spec-fixed inputs override yours: {fixed})" if fixed else ""
        return ("\n".join(out.lines) + "\nmetrics: " + ", ".join(f"{k}@{case}={v:.4g}" for k, v in out.metrics.items()) + note
                + "\nassumptions: " + "; ".join(out.assumptions) + "\nsources: " + "; ".join(out.sources))

    def t_set_robot(self, robot: dict) -> str:
        from oresme.tools import robot as rb
        try:
            rb.validate(robot)
            rb.all_props({**robot, "links": [l for l in robot["links"] if "solid" not in l and "step" not in l]})
        except (rb.RobotError, KeyError, TypeError, ValueError) as e:
            return f"robot rejected: {type(e).__name__}: {e}"
        self.st.robot = json.loads(json.dumps(robot))
        for l in self.st.robot["links"]:
            if "solid" in l or "step" in l:
                l.setdefault("density_g_cm3", self.st.material.density_g_cm3)
        (self.st.project / "robot.json").write_text(json.dumps(self.st.robot, indent=2))
        return f"robot stored (hash {self.st.design_hash()}); previous measurements are stale. Call build (if links use CAD solids) then robot_check."

    def t_stance_check(self, com_xy_mm: list, foot_points_mm: list, axle_xy_mm: list | None = None) -> str:
        from oresme.tools import balance as bl
        m = bl.stance_metrics(com_xy_mm, foot_points_mm, axle_xy_mm)
        for k, v in m.items():
            self.st.record(Measurement(k, v, Evidence.CALCULATED, "balance.stance_metrics (given COM and contact geometry)"))
        return ", ".join(f"{k}={v:.4g}" for k, v in m.items())

    def t_hand_check(self, servo_torque_nmm: float, spool_core_radius_mm: float, grasp_need_mm: dict, **kw) -> str:
        from oresme.tools import tendon_check as tc
        m = tc.hand_metrics(servo_torque_nmm, spool_core_radius_mm, grasp_need_mm, **kw)
        for k in ("fingertip_force_n", "tendon_check_fail"):
            self.st.record(Measurement(k, m[k], Evidence.CALCULATED, "tendon_check.hand_metrics (efficiency/moment arm assumed)"))
        return f"fingertip_force_n={m['fingertip_force_n']:.4g}, tendon_check_fail={m['tendon_check_fail']:.0f}, travel {m['travel_mm']} mm; issues: {m['issues']}"

    def t_robot_check(self, case: str) -> str:
        from oresme.tools import robot as rb
        st = self.st
        c = next((x for x in st.spec.pose_cases if x.id == case), None)
        if c is None:
            return f"error: unknown pose case {case!r}; defined by the spec: {[x.id for x in st.spec.pose_cases]}"
        if not st.robot:
            return "error: no robot yet; call set_robot"
        r = json.loads(json.dumps(st.robot))
        cad = [l for l in r["links"] if "solid" in l or "step" in l]
        if cad and (e := self._need_build()):
            return e
        for l in cad:
            l.setdefault("density_g_cm3", st.material.density_g_cm3)
        res = rb.analyze_pose(r, {"id": c.id, "joints": c.joints, "payload_kg": c.payload_kg, "reach_mm": c.reach_mm,
                                  "torque_limit_nm": c.torque_limit_nm, "extra": c.extra, "kp_nm_rad": c.kp_nm_rad} | ({} if c.kp_nm_rad else {"kp_nm_rad": rb.KP_DEFAULT}), st.step)
        for k, (v, ev) in res["metrics"].items():
            st.record(Measurement(f"{k}@{case}", v, Evidence(ev), "robot.analyze_pose (rigid links)" + (" + MuJoCo" if ev == "simulated" else "")))
        return "\n".join(res["lines"]) + "\nassumptions: " + "; ".join(res["assumptions"])

    # ---- structural frames ----
    def _frame(self):
        st = self.st
        if st.frame:
            return st.frame
        f = st.step.with_name("frame.json") if st.step else None      # a frame embedded in the CAD script (frame_solid) leaves frame.json beside the STEP
        return json.loads(f.read_text()) if f is not None and st.built_hash == st.design_hash() and f.exists() else None

    def t_set_frame(self, frame: dict) -> str:
        from oresme.tools import frames as fm
        st = self.st
        try:
            fr = fm.Frame(frame)
            sm = fm.summary(fr, st.spec.materials)
            fm.cut_list(fr, st.spec.materials)
        except (fm.FrameError, KeyError, TypeError, ValueError) as e:
            return f"frame rejected: {type(e).__name__}: {e}"
        st.frame = json.loads(json.dumps(frame))
        for k, v in sm.items():
            st.record(Measurement(k, v, Evidence.CALCULATED, "frames.summary: centreline length x catalogue section area x library density"))
        (st.project / "frame.json").write_text(json.dumps(st.frame, indent=2))
        cases = [c.id for c in st.spec.frame_cases]
        return (f"frame stored (hash {st.design_hash()}); previous measurements are stale. {int(sm['member_count'])} members, {sm['frame_total_length_mm']:.0f} mm, "
                f"{sm['frame_mass_g']:.0f} g (centreline). Call frame_check for a spec case {cases}; build writes the solids, BOM and cut list.")

    def t_frame_check(self, case: str) -> str:
        from oresme.tools import frames as fm
        st = self.st
        c = next((x for x in st.spec.frame_cases if x.id == case), None)
        if c is None:
            return f"error: unknown frame case {case!r}; defined by the spec: {[x.id for x in st.spec.frame_cases]}"
        frame = self._frame()
        if frame is None:
            return "error: no frame yet; call set_frame (or build a script that uses frames.frame_solid)"
        try:
            ms, notes = fm.frame_metrics(frame, fm.frame_case_dict(c), st.spec.materials)
            sm = fm.summary(frame, st.spec.materials)
        except fm.FrameError as e:
            return f"frame error: {e}"
        brk = any(j == "bracket" or (isinstance(j, dict) and j.get("type") == "bracket") for j in [*(frame.get("joints") or {}).values(), frame.get("joint_default")]) \
            or any("bracket" in (m.get("ends") or []) for m in frame.get("members", []))
        src = "frames.analyze: 3-D beam elements on catalogue sections (assumed)" + (" with ASSUMED corner-bracket rotational stiffness" if brk else "")
        for k, v in ms.items():
            st.record(Measurement(f"{k}@{case}", v, Evidence.SIMULATED, src))
        for k, v in sm.items():
            st.record(Measurement(k, v, Evidence.CALCULATED, "frames.summary"))
        return f"Frame {case}:\n" + "\n".join(f"{k}@{case} = {v:.5g}" for k, v in ms.items()) + "\n" + "\n".join(notes) + "\nassumptions: " + src

    def t_mechanism_check(self, case: str) -> str:
        from oresme.tools import mechanism as mc
        st = self.st
        c = next((x for x in st.spec.motion_cases if x.id == case), None)
        if c is None:
            return f"error: unknown motion case {case!r}; defined by the spec: {[x.id for x in st.spec.motion_cases]}"
        if (e := self._need_build()):
            return e
        mj = st.step.with_name("mech.json")
        if not mj.exists():
            return "error: the built design declares no MECH; add MECH = {...} to the script (see the tool list), then set_design and build"
        try:
            ms = mc.run_isolated(st.step, json.loads(mj.read_text()), c.worker_dict(), st.part_density(), st.material.density_g_cm3)
        except mc.MechError as e:
            return f"error: {e}"
        lines = []
        for k, v, ev, src in ms:
            if v != v:
                lines.append(f"{k}@{case} = n/a (not measurable: all poses interfere)")
                continue
            st.record(Measurement(f"{k}@{case}", float(v), Evidence(ev), src))
            lines.append(f"{k}@{case} = {v:.5g}  [{ev}]")
        return "\n".join(lines) + "\nassumptions: rigid bodies; no friction, backlash or compliance; interference is geometric (boolean overlap volume); the sweep range, step count and tolerance come from the spec"

    # ---- standards: fits, tolerance stack-up, hardware ----
    def t_fit(self, nominal: float | None = None, fit: str | None = None) -> str:
        from oresme.tools import fits as fits_mod
        spec_fits = self.st.spec.fits
        note = ""
        if spec_fits:   # the spec owns the fit; the agent cannot pick an easier one
            f0 = next((f for f in spec_fits if fit and f.get("fit") == fit), spec_fits[0])
            if (nominal, fit) != (None, None) and (float(nominal or f0["nominal"]) != float(f0["nominal"]) or fit != f0["fit"]):
                note = f"\n(spec fixes the fit as {f0['nominal']} {f0['fit']}; your arguments were ignored)"
            nominal, fit = f0["nominal"], f0["fit"]
        if nominal is None or fit is None:
            return "error: fit needs nominal (mm) and fit (e.g. H7/g6)"
        r = fits_mod.fit(float(nominal), fit)
        for metric, v in (("fit_min_clearance_mm", r.min_clearance_mm), ("fit_max_clearance_mm", r.max_clearance_mm)):
            self.st.record(Measurement(metric, v, Evidence.CALCULATED, "fits.fit (ISO 286)"))
        return r.render() + note

    def t_stackup(self, dims: list | None = None, limit_lo: float | None = None, limit_hi: float | None = None) -> str:
        from oresme.tools.stackup import stackup
        note = ""
        if self.st.spec.stacks:   # the spec owns the dimension list and the limits
            s0 = self.st.spec.stacks[0]
            if dims is not None and dims != s0["dims"]:
                note = "\n(spec fixes the dimension chain and limits; your dims were ignored)"
            dims, limit_lo, limit_hi = s0["dims"], s0.get("limit_lo"), s0.get("limit_hi")
        if not dims:
            return "error: stackup needs dims [{name, nominal, tol, sign}]"
        r = stackup(list(dims), limit_lo, limit_hi)
        vals = {"stack_wc_min": r.wc_min, "stack_wc_max": r.wc_max, "stack_rss_3sigma_lo": r.rss_lo, "stack_rss_3sigma_hi": r.rss_hi}
        if r.pct_out is not None:
            vals["stack_pct_out"] = r.pct_out
        for metric, v in vals.items():
            self.st.record(Measurement(metric, v, Evidence.CALCULATED, "stackup (worst case / RSS / seeded Monte-Carlo)"))
        return r.render() + note

    def t_part(self, kind: str, size=None, brand: str | None = None) -> str:
        from oresme.tools.standard_parts import lookup
        return json.dumps(lookup(kind, size, brand))

    # ---- materials ----
    def _mats(self):
        """(parts, {label: Material}, uniform Material) of the current build; parts is None for foreign geometry."""
        st = self.st
        parts = load_parts(st.step) if st.step else None
        pm = st.part_mats(parts)
        mat = next(iter(pm.values())) if pm and len({m.name for m in pm.values()}) == 1 else st.material
        return parts, pm, mat

    def _build_dir(self, *mats):
        """Build direction (model coordinates) of the chosen print orientation when a printed material is in play, else None."""
        st = self.st
        if not any(m.anisotropic for m in mats) or process_for(st.material.name) not in ("fdm", "resin"):
            return None
        try:
            self._print_record()
            return tuple(st.print_details["orientation"]["dir"])
        except Exception:
            return None

    def t_set_materials(self, mapping: dict) -> str:
        from oresme.calc.materials import ALIASES, MATERIALS
        sp, errs, new = self.st.spec, [], {}
        if not sp.agent_chooses_material:
            return "error: the spec fixes the materials (no agent_chooses_material); you cannot change them"
        for label, name in (mapping or {}).items():
            name = ALIASES.get(name, name)
            cand = sp.agent_chooses_material.get(label) if label in sp.agent_chooses_material else sp.agent_chooses_material.get("*")
            if label in sp.materials:
                errs.append(f"{label}: material is fixed by the spec ({sp.materials[label]})")
            elif cand is None:
                errs.append(f"{label}: the spec lets you choose only for {sorted(sp.agent_chooses_material)}")
            elif name not in cand or name not in MATERIALS:
                errs.append(f"{label}: {name!r} is not an allowed candidate; choose from {cand}")
            else:
                new[label] = name
        if errs:
            return "error (nothing applied): " + "; ".join(errs)
        self.st.part_materials.update(new)
        return f"materials set {self.st.part_materials} (hash {self.st.design_hash()}); previous measurements are stale. Call build."

    def t_compare_materials(self, candidates: list, load_case: str | None = None, thermal_case: str | None = None) -> str:
        from .matcompare import compare_materials, render
        st = self.st
        if (e := self._need_build()):
            return e
        lc = next((c for c in st.spec.load_cases if c.id == load_case), None) if load_case else None
        tc = next((c for c in st.spec.thermal_cases if c.id == thermal_case), None) if thermal_case else None
        if load_case and lc is None:
            return f"error: unknown load case {load_case!r}; defined: {[c.id for c in st.spec.load_cases]}"
        if thermal_case and tc is None:
            return f"error: unknown thermal case {thermal_case!r}; defined: {[c.id for c in st.spec.thermal_cases]}"
        if not candidates or len(candidates) > 8:
            return "error: give 1-8 candidate material names"
        rows = compare_materials(st.step, list(candidates), lc, tc, st.spec.fea_mesh_size, mesh_fn=self._mesh,
                                 load_axes=[a for c in st.spec.load_cases for a in print3d.load_axes_from_lc(c)], allow_supports=st.spec.supports_allowed)
        return render(rows) + "\n(nothing recorded in the ledger; the project material is unchanged)"

    # ---- analysis ----
    def t_fea(self, load_case: str, mesh_size: float | None = None) -> str:   # mesh_size accepted but ignored: fixed by spec
        st = self.st
        lc = next((c for c in st.spec.load_cases if c.id == load_case), None)
        if lc is None:
            return f"error: unknown load case {load_case!r}; defined: {[c.id for c in st.spec.load_cases]}"
        if st.step is None or st.built_hash != st.design_hash():
            return "error: design changed since last build; call build first"
        try:
            parts, pm, mat = self._mats()
            ms, notes, n = fea_measurements(st.step, mat, lc, st.spec.fea_mesh_size, build_dir=self._build_dir(*(pm or {"": mat}).values()),
                                            parts=parts, part_mats=pm)
        except FeaError as e:
            return f"FEA error: {e}"
        for key, m in ms.items():
            st.record(m, key)
        return f"FEA {lc.id} ({n} elements):\n" + "\n".join(f"{k} = {m.value:.5g}" for k, m in ms.items()) + "\n" + "\n".join(notes)

    def _case_run(self, kind: str, case: str, pool, fn, label: str) -> str:
        st = self.st
        c = next((x for x in pool if getattr(x, "id", x) == case), None)
        if c is None:
            return f"error: unknown {kind} case {case!r}; defined by the spec: {[getattr(x, 'id', x) for x in pool]}"
        if st.step is None or st.built_hash != st.design_hash():
            return "error: design changed since last build; call build first"
        try:
            ms, notes, n = fn(c)
        except FeaError as e:
            return f"{label} error: {e}"
        for key, m in ms.items():
            st.record(m, key)
        return f"{label} {case} ({n} elements):\n" + "\n".join(f"{k} = {m.value:.5g}" for k, m in ms.items()) + "\n" + "\n".join(notes)

    def t_modal(self, case: str) -> str:
        st = self.st
        return self._case_run("modal", case, st.spec.modal_cases, lambda c: modal_measurements(st.step, self._mats()[2], c, st.spec.fea_mesh_size, *self._mats()[:2]), "Modal")

    def t_buckle(self, case: str) -> str:
        st = self.st
        pool = [c for c in st.spec.load_cases if c.id in st.spec.buckling_cases]
        return self._case_run("buckling", case, pool, lambda c: buckling_measurements(st.step, self._mats()[2], c, st.spec.fea_mesh_size, *self._mats()[:2]), "Buckling")

    def t_thermal(self, case: str) -> str:
        st = self.st
        return self._case_run("thermal", case, st.spec.thermal_cases, lambda c: thermal_measurements(st.step, self._mats()[2], c, st.spec.fea_mesh_size, *self._mats()[:2]), "Thermal")
