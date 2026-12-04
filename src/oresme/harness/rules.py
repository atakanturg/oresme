"""Process rules distilled from knowledge/mechanical.md. Two tiers, like a real release review:
GATE rules are hard floors that block delivery; ADVICE rules are reported but never block.
Each rule carries its source and a confidence note; thresholds from vendor guides are not standards."""
from __future__ import annotations

from dataclasses import dataclass

from .requirements import Requirement
from .validation import Measurement
from oresme.tools.detail import VAGUE_MIN_SCORE
from oresme.tools.joints import CLR_HI, CLR_LO

FDM_MATERIALS = {"PLA", "PETG", "ABS", "ASA", "PA12", "TPU"}
RESIN_MATERIALS = {"Resin"}


@dataclass(frozen=True)
class Rule:
    id: str
    text: str
    metric: str          # may contain @LC (expanded per load case)
    comparator: str
    target: float
    unit: str
    tier: str            # "gate" | "advice"
    source: str
    conditional: bool = False   # binds only once its metric has been measured (e.g. a layout was run)


FDM = [
    Rule("P-FDM-1", "FDM minimum printable wall 0.8 mm (5th-percentile thickness)", "wall_thickness_p05_mm", ">=", 0.8, "mm", "gate", "vendor guides (mechanical.md #1)"),
    Rule("P-FDM-2", "FDM recommended wall >= 1.2 mm (5th-percentile thickness)", "wall_thickness_p05_mm", ">=", 1.2, "mm", "advice", "vendor guides (mechanical.md #1)"),
    Rule("P-FDM-3", "FDM holes should be >= 2.0 mm diameter", "min_hole_diameter_mm", ">=", 2.0, "mm", "advice", "mechanical.md #3"),
]
_PR = "knowledge/printing.md"
FDM_PRINT = [   # measured by the print3d tools (build runs them automatically for FDM); they bind once measured
    Rule("P-3D-1", "Mesh is watertight and manifold (slicers need a closed solid)", "mesh_watertight", "==", 1.0, "", "gate", "slicer requirement; trimesh topology check"),
    Rule("P-3D-2", "Min feature (1st-percentile wall) >= nozzle 0.4 mm", "min_feature_mm", ">=", 0.4, "mm", "gate", "extrusion cannot be thinner than the nozzle; " + _PR),
    Rule("P-3D-3", "Longest unsupported bridge <= 10 mm without supports", "longest_bridge_mm", "<=", 10.0, "mm", "advice", "FDM bridging guides (~10 mm for PLA, cooled); " + _PR + " (assumed)"),
    Rule("P-3D-4", "Support-needing surface <= 5 % in the best orientation", "support_fraction", "<=", 0.05, "", "advice", "orientation search, 45 deg overhang rule; " + _PR),
    Rule("P-3D-5", "Walls/gaps between facing walls >= 0.3 mm (else they fuse)", "min_gap_between_walls_mm", ">=", 0.3, "mm", "advice", "mechanical.md #3 (0.2-0.3 mm moving-joint clearance); " + _PR),
    Rule("P-3D-6", "Warp risk (assumed heuristic) <= 0.55", "warp_risk", "<=", 0.55, "", "advice", "heuristic: material coefficient x first-layer size x height; not simulated"),
    Rule("P-3D-7", "Degenerate (zero-area) faces", "degenerate_faces", "<=", 0.0, "", "advice", "mesh hygiene"),
]
FDM_NOSUPPORT = [   # added when the spec says supports are not allowed: the advice above becomes a hard gate
    Rule("P-3D-3G", "No support allowed: longest bridge <= 10 mm", "longest_bridge_mm", "<=", 10.0, "mm", "gate", "spec: supports_allowed = false; " + _PR),
    Rule("P-3D-4G", "No support allowed: support-needing surface <= 2 % in the best orientation", "support_fraction", "<=", 0.02, "", "gate", "spec: supports_allowed = false; " + _PR),
]
RESIN = [
    Rule("P-SLA-1", "Resin mesh is watertight", "mesh_watertight", "==", 1.0, "", "gate", "slicer requirement"),
    Rule("P-SLA-2", "Resin minimum wall 0.8 mm (p05 thickness)", "wall_thickness_p05_mm", ">=", 0.8, "mm", "gate", "Formlabs/vendor guides ~0.4-1 mm; 0.8 mm conservative (assumed)"),
    Rule("P-SLA-3", "Resin holes should be >= 0.5 mm (drain/vent holes >= 3.5 mm in hollowed parts)", "min_hole_diameter_mm", ">=", 0.5, "mm", "advice", "vendor guides (assumed)"),
]
FEA = [
    Rule("V-FEA-1", "FEA deflection changes <= 5% between mesh levels", "fea_deflection_change_pct@{lc}", "<=", 5.0, "%", "gate", "NAFEMS-style convergence (mechanical.md #14, secondhand)"),
    Rule("V-FEA-2", "Peak stress should not grow >10% with refinement (else singular)", "fea_stress_growth_pct@{lc}", "<=", 10.0, "%", "advice", "mechanical.md #15"),
]


ELEC = [
    Rule("E-ERC-1", "KiCad ERC reports no errors", "erc_errors", "==", 0.0, "", "gate", "knowledge/electronics.md #1"),
    Rule("E-CONN-1", "Simulated netlist equals the KiCad-checked netlist", "connectivity_ok", "==", 1.0, "", "gate", "consistency of ERC and SPICE"),
    Rule("E-PCB-1", "KiCad DRC (default rules) reports no violations on the layout", "drc_violations", "==", 0.0, "", "gate", "kicad-cli pcb drc; applies only once a layout was run", True),
    Rule("E-PCB-2", "Layout has no unconnected items after routing", "unconnected_items", "==", 0.0, "", "gate", "kicad-cli pcb drc; applies only once a layout was run", True),
    Rule("E-ERC-2", "KiCad ERC warnings should be reviewed", "erc_warnings", "<=", 0.0, "", "advice", "knowledge/electronics.md #1"),
    # ratings at the simulated operating point (ratio = stress / catalogue limit; limits are datasheet-typical, assumed); bind once simulate ran
    *[Rule(f"E-RATE-{k.upper()}", f"{txt} within rating at the simulated operating point", f"rate:{k}", "<=", 1.0, "", "gate",
           "harness catalogue limits (tools/parts.py, datasheet-typical, assumed)", True)
      for k, txt in (("res", "resistor power/voltage"), ("cap", "capacitor voltage/ripple"), ("ind", "inductor saturation/heating"),
                     ("diode", "diode/LED/zener current, voltage, power"), ("bjt", "BJT Ic/Vce/Pd"), ("fet", "FET Id/Vds/Vgs/Pd"),
                     ("reg", "regulator input/current/junction temperature/dropout"), ("ic", "IC supply/IO limits"))],
    Rule("E-RATE-DER", "no part above 80 % of a rating (derating)", "rate_worst", "<=", 0.8, "", "advice", "common derating practice (UNSOURCED)"),
    Rule("E-RATE-POL", "every stress within the selected derating policy (spec.sim.derating_policy: consumer|industrial|conservative; default industrial)", "rate_policy", "<=", 1.0, "",
         "advice", "rules of thumb in tools/derating.py (NOT a standard); catalogue ratings are datasheet-typical, assumed", True),
    Rule("E-USBC-1", "USB-C sink has 5.1 k pull-downs on CC1/CC2", "usbc_cc_missing", "==", 0.0, "", "gate", "USB Type-C spec sink Rd (knowledge/electronics.md)", True),
    Rule("E-REG-1", "no paralleled switching regulators sharing a feedback net or one output rail (unless a parallel_reason is stated)", "parallel_regs", "==", 0.0, "", "gate", "single-rail briefs need one regulator; paralleled buck ICs fight over one divider/output"),
    Rule("E-DEC-1", "every IC supply pin has a capacitor to GND on its net", "ic_decap_missing", "<=", 0.0, "", "advice", "knowledge/electronics.md #2"),
    Rule("E-PIN-1", "no datasheet-table error on any catalogue part (floating mandatory/CMOS-input pin, missing catch/flyback diode or program resistor, rail above the table's abs-max)", "pin_errors", "==", 0.0, "", "gate",
         "tools/pincheck.py table: pin roles from the catalogue, other numbers library-typical and UNVERIFIED against datasheets", True),
    Rule("E-PIN-2", "datasheet-table recommendations met (decoupling/bulk caps, pull-ups, recommended operating range)", "pin_warnings", "<=", 0.0, "", "advice",
         "tools/pincheck.py table (library-typical, UNVERIFIED); read the real datasheet", True),
    Rule("E-FW-1", "MCU pin functions exist on the pins they are assigned to", "fw_unavailable_functions", "==", 0.0, "", "gate", "board pin-function table (assumed transcription)", True),
    Rule("E-FW-2", "no peripheral signal assigned to two pins", "fw_pin_conflicts", "==", 0.0, "", "gate", "board pin-function table (assumed transcription)", True),
    Rule("E-FW-3", "every connected MCU signal pin has a firmware function assigned", "fw_unassigned_pins", "<=", 0.0, "", "advice", "pin-assignment plan"),
    Rule("E-PCB-3", "power traces are wide enough for the known net currents (IPC-2221, 10 C rise, 1 oz)", "trace_width_short_count", "==", 0.0, "", "gate", "IPC-2221; applies only once a layout was run", True),
    Rule("E-PCB-6", "narrowest power-net segment meets IPC-2221 width (ratio >= 1; power-named nets assumed >= 1 A)", "pcb:min_power_trace_margin", ">=", 1.0, "", "gate", "IPC-2221 external, 10 C rise, 1 oz (tools/pcbaudit.py)", True),
    Rule("E-PCB-7", "capacitor/inductor values are physically plausible in their footprints", "pcb:footprint_value_bad", "==", 0.0, "", "gate", "MLCC/electrolytic size tables, rules of thumb (tools/pcbaudit.py)", True),
    Rule("E-PCB-8", "every component has a silkscreen reference designator", "pcb:silk_ref_missing", "==", 0.0, "", "gate", "assembly practice (tools/pcbaudit.py)", True),
    Rule("E-PCB-9", "switching hot loop compact: inductor, catch diode and input cap within 8 mm of the regulator IC", "pcb:hotloop_max_mm", "<=", 8.0, "mm", "gate", "layout practice for buck regulators (tools/pcbaudit.py)", True),
    Rule("E-PCB-4", "decoupling capacitors within 6 mm of the IC supply pin", "decap_far_count", "<=", 0.0, "", "advice", "knowledge/electronics.md #2"),
    Rule("E-PCB-5", "connectors sit within 6 mm of the board edge", "connector_edge_mm", "<=", 6.0, "mm", "advice", "placement practice (UNSOURCED)"),
]


def process_for(material: str) -> str | None:
    if material in FDM_MATERIALS:
        return "fdm"
    if material in RESIN_MATERIALS:
        return "resin"
    from oresme.calc.materials import ALIASES, MATERIALS      # the sourced library knows more print materials (PC, PEEK, PA6-CF, Resin-Tough, ...)
    m = MATERIALS.get(ALIASES.get(material, material))
    return {"fdm": "fdm", "sla": "resin"}.get(m.process) if m else None

MFG_PROCESSES = ("cnc", "sheet_metal", "injection_mold", "cast")
METALS = {"Al6061-T6", "Al7075-T6", "Al5052-H32", "Steel-1018", "Steel-4140", "SS304", "SS316", "Ti-6Al-4V", "Brass-C360", "Copper-C110", "Mg-AZ31B"}


def mfg_process(spec) -> str | None:
    """Non-print manufacturing process of a mechanical spec: the harness-owned spec.process, else 'cnc' for a metal, else None."""
    p = getattr(spec, "process", "") or ""
    if p in MFG_PROCESSES:
        return p
    if p or getattr(spec, "discipline", "mechanical") != "mechanical":
        return None
    from oresme.calc.materials import ALIASES
    return "cnc" if ALIASES.get(spec.material, spec.material) in METALS else None


def mfg_rules(spec) -> list[Rule]:
    """DFM rules per process (knowledge/manufacturing.md). Gates only for impossibilities of an EXPLICIT spec.process; the rest is advice."""
    proc, explicit = mfg_process(spec), (getattr(spec, "process", "") or "") in MFG_PROCESSES
    K = "knowledge/manufacturing.md"
    out: list[Rule] = []
    if proc == "cnc":
        cd = getattr(spec, "cutter_dia_mm", None)
        if cd:
            out.append(Rule("M-CNC-1", f"Internal corner radius >= cutter radius ({cd / 2:g} mm; spec cutter {cd:g} mm)", "min_internal_radius_mm", ">=", cd / 2, "mm", "gate",
                            "a round cutter cannot cut a smaller internal radius; cutter set by the spec; " + K))
        else:
            out.append(Rule("M-CNC-1", "Internal corner radius >= 1 mm (a 2 mm cutter; sharp corners need EDM/broaching)", "min_internal_radius_mm", ">=", 1.0, "mm", "advice", "shop practice (assumed); " + K))
        out += [Rule("M-CNC-2", "All surfaces visible from some axis direction (no undercut for 3-axis)", "cnc_unreachable_all_fraction", "<=", 0.005, "", "advice", "ray visibility along +-X/Y/Z; " + K),
                Rule("M-CNC-3", "Drilled hole depth <= 5 x diameter (deeper needs peck/deep-hole drilling)", "drill_depth_ratio_max", "<=", 5.0, "", "advice", "common drill guides (3-5 xD standard, ~10 xD special); " + K),
                Rule("M-CNC-4", "Pocket depth <= 4 x its narrow width (tool reach, deflection, chip evacuation)", "pocket_depth_ratio_max", "<=", 4.0, "", "advice", "common CNC guides (depth <= 3-4 x cutter dia); " + K),
                Rule("M-CNC-5", "Wall/floor thickness (p05) >= 0.8 mm in metal (chatter, deflection)", "wall_thickness_p05_mm", ">=", 0.8, "mm", "advice", "common CNC guides (0.5-1 mm metal minimum); " + K),
                Rule("M-CNC-6", "Setups <= 3 (each re-fixturing costs time and adds position error)", "cnc_setups", "<=", 3.0, "", "advice", "cost heuristic (assumed); " + K)]
    elif proc == "sheet_metal":
        from oresme.tools.mfg import min_bend_ratio
        r = min_bend_ratio(spec.material)
        st = getattr(spec, "sheet_thickness_mm", None)
        if explicit:
            out.append(Rule("M-SM-0", "The part is a constant-thickness sheet (>= 60 % of the surface at one thickness)", "sheet_constant_fraction", ">=", 0.6, "", "gate", "process=sheet_metal in the spec; mfg.py thickness analysis"))
        if st:
            out += [Rule("M-SM-7", f"Sheet thickness >= {st:g} mm (spec) - 0.05", "sheet_thickness_mm", ">=", st - 0.05, "mm", "gate", "spec: sheet thickness"),
                    Rule("M-SM-8", f"Sheet thickness <= {st:g} mm (spec) + 0.05", "sheet_thickness_mm", "<=", st + 0.05, "mm", "gate", "spec: sheet thickness")]
        out += [Rule("M-SM-1", f"Inside bend radius >= {r:g} x thickness for {spec.material} (cracking)", "bend_radius_ratio_min", ">=", r, "", "advice", "press-brake handbook minimum bend radius (ASSUMED table in tools/mfg.py); " + K),
                Rule("M-SM-2", "Hole edge to sheet edge >= 1.5 x thickness", "sm_hole_edge_ratio_min", ">=", 1.5, "", "advice", "sheet-metal DFM guides (1.5-2 t); " + K),
                Rule("M-SM-3", "Hole edge to bend tangent line >= 2 x thickness (hole distortion)", "sm_hole_bend_ratio_min", ">=", 2.0, "", "advice", "sheet-metal DFM guides (2-2.5 t + R from the bend line); " + K),
                Rule("M-SM-4", "End flange (tangent line to edge) >= 3 x thickness", "sm_flange_min_ratio", ">=", 3.0, "", "advice", "die width rule (min flange ~ 0.5 x V, V ~ 6-8 t); " + K),
                Rule("M-SM-5", "Thickness is a stock sheet size", "sheet_nonstandard", "==", 0.0, "", "advice", "usual metric stock sizes (tools/mfg.py); " + K)]
    elif proc in ("injection_mold", "cast"):
        mold = proc == "injection_mold"
        dd = getattr(spec, "draft_deg", None)
        out.append(Rule("M-MOLD-1", "No undercuts on a 2-part tool at the best pull direction" if mold else "Undercuts need loose cores in casting (cost)", "undercut_count", "==", 0.0, "",
                        "gate" if mold and explicit else "advice", "pull-direction search by ray visibility; " + K))
        if dd:
            out.append(Rule("M-MOLD-2", f"Minimum wall draft >= {dd:g} deg (spec)", "min_draft_deg", ">=", dd, "deg", "gate" if explicit else "advice", "spec: draft; " + K))
        else:
            out.append(Rule("M-MOLD-2", "Minimum wall draft >= 1 deg", "min_draft_deg", ">=", 1.0, "deg", "advice", "common practice 0.5-2 deg (textured faces need more); " + K))
        out += [Rule("M-MOLD-3", "Wall thickness max/min (p95/p05) <= 2 (uniform walls, less sink/warp)", "wall_ratio", "<=", 2.0, "", "advice", "moulding guides (+-25 % of nominal); " + K),
                Rule("M-MOLD-4", "Rib thickness / wall <= 0.6 (sink marks)", "rib_wall_ratio", "<=", 0.6, "", "advice", "moulding guides (0.5-0.6 t); heuristic detection; " + K)]
    return out


_DT = "tools/detail.py (QUALITY HEURISTIC, not a correctness claim)"


def detail_rules(spec) -> list[Rule]:
    """Detail / realism rules. ADVICE always (they only speak once the detail metrics exist and the design is multi-part or has a known object class);
    GATE only when the intent compiler enabled `detail_min` (vague / showpiece / consumer-product prompt for a known object class)."""
    out = [Rule("D-DET-A1", f"Detail score >= {VAGUE_MIN_SCORE:g}/100 (not just plain bars and boxes)", "detail_score", ">=", VAGUE_MIN_SCORE, "", "advice", _DT),
           Rule("D-DET-A2", "At most 30 % of parts are plain boxes (<= 6 planar faces)", "detail_slab_fraction", "<=", 0.3, "", "advice", _DT),
           Rule("D-DET-A3", "All expected components of the object class are present (by solid label)", "detail_components_missing", "<=", 0.0, "", "advice", _DT)]
    dm = getattr(spec, "detail_min", None)
    if dm is not None:
        out += [Rule("D-DET-1", f"Detail score >= {dm:g}/100 (spec: vague/showpiece request for {', '.join(getattr(spec, 'detail_objects', []) or ['a product'])})",
                     "detail_score", ">=", float(dm), "", "gate", "spec: detail_min; " + _DT)]
        if getattr(spec, "detail_min_parts", 0):
            out.append(Rule("D-DET-2", f"At least {spec.detail_min_parts} distinct solids for this object class", "detail_distinct_parts", ">=", float(spec.detail_min_parts), "", "gate",
                            "defaults.json detail.min_parts; " + _DT))
        out.append(Rule("D-DET-3", "At least 60 % of the expected components are present (by solid label)", "detail_components_found_fraction", ">=", 0.6, "", "gate",
                        "defaults.json detail.must_include; label-based; " + _DT))
    return out


_JT = "tools/joints.py (geometric screen, not proof the joint works or prints)"


def joint_rules(spec) -> list[Rule]:
    """Pin/axle engagement, fused joints, floating parts, clearance window, finger sweep: ADVICE always (they only speak once the metrics exist),
    GATE when spec.joints_gate (articulated print classes). Proportions are advice only (labelled human-like heuristic)."""
    t = "gate" if getattr(spec, "joints_gate", False) else "advice"
    return [Rule("J-JNT-1", "Every joint has a pin/axle through bores in both parts (clearance 0.15-0.6 mm, engagement >= 2 diameters)", "joint_pin_missing", "<=", 0.0, "", t, _JT),
            Rule("J-JNT-2", "No joined parts fused (gap >= 0.05 mm at every joint)", "fused_joint_count", "<=", 0.0, "", t, _JT),
            Rule("J-JNT-3", "Assembly is one connected piece (no floating parts)", "assembly_connected_components", "<=", 1.0, "", t, _JT),
            Rule("J-JNT-4", "Pin/bore radial clearance >= 0.15 mm (below it the joint seizes when printed)", "joint_clearance_min_mm", ">=", CLR_LO, "mm", t, _JT),
            Rule("J-JNT-5", "Pin/bore radial clearance <= 0.6 mm (above it the joint is sloppy)", "joint_clearance_max_mm", "<=", CLR_HI, "mm", "advice", _JT),
            Rule("J-JNT-6", "Finger phalanx length/width >= 1.8 (reads as a finger)", "slender_part_ratio_min", ">=", 1.8, "", "advice", _JT + "; human-like proportion HEURISTIC"),
            Rule("J-JNT-7", "Palm length / (3 x phalanx length) >= 0.7", "palm_finger_length_ratio", ">=", 0.7, "", "advice", _JT + "; human-like proportion HEURISTIC"),
            Rule("J-JNT-8", "Palm length / (3 x phalanx length) <= 1.6", "palm_finger_length_ratio", "<=", 1.6, "", "advice", _JT + "; human-like proportion HEURISTIC"),
            Rule("J-JNT-10", "Every part sits near the axis of the joint it is bound to (> 2x part size away = misplaced part or wrong link)", "joint_origin_far_count", "<=", 0.0, "", "advice", _JT),
            Rule("J-JNT-9", "Joint sweep to limits adds no interference (<= 1 mm3, rigid links, tendons not modelled)", "finger_sweep_interference_mm3", "<=", 1.0, "mm3", t, _JT)]


def rules_for(spec) -> list[Rule]:
    out: list[Rule] = []
    if getattr(spec, "discipline", "mechanical") == "electronics":
        extra = []
        if (spec.sim or {}).get("e_series"):
            extra.append(Rule("E-STD-1", f"all R/C/L values are standard {spec.sim['e_series']} values", "nonstandard_values", "==", 0.0, "", "gate",
                              "purchasable values (knowledge/electronics.md)"))
        return list(ELEC) + extra
    proc = process_for(spec.material)
    if (getattr(spec, "process", "") or "") in MFG_PROCESSES:
        proc = None     # explicit non-print process: the print rules do not apply
    out += mfg_rules(spec)
    out += detail_rules(spec)
    out += joint_rules(spec)
    if proc == "fdm":
        out += FDM + FDM_PRINT
        if not getattr(spec, "supports_allowed", True):
            out += FDM_NOSUPPORT
    elif proc == "resin":
        out += RESIN
    for lc in spec.load_cases:
        out += [Rule(r.id + f"/{lc.id}", r.text + f" ({lc.id})", r.metric.format(lc=lc.id), r.comparator, r.target,
                     r.unit, r.tier, r.source) for r in FEA]
    for tc in getattr(spec, "thermal_cases", []) or []:    # material-aware: the simulated peak must stay under the material's max service temperature
        out.append(Rule(f"M-TMAX/{tc.id}", f"Peak temperature stays below the material's max service temperature ({tc.id})", f"max_temp_margin_c@{tc.id}", ">=", 0.0, "C",
                        "gate", "library tmax_c (typical handbook, assumed) vs simulated peak; polymers are limited by creep/softening below Tg"))
    if getattr(spec, "service_temp_c", None) is not None:
        out.append(Rule("M-SVC-1", f"Every material's max service temperature >= stated {spec.service_temp_c:g} C", "material_service_margin_c", ">=", 0.0, "C",
                        "gate", "library tmax_c (typical handbook, assumed) vs the spec's stated service temperature"))
    return out


def as_requirement(r: Rule) -> Requirement:
    return Requirement(r.id, r.text, r.metric, r.comparator, r.target, r.unit)


PCB_METRICS = {"drc_violations", "unconnected_items", "trace_width_short_count", "pcb:min_power_trace_margin", "pcb:footprint_value_bad", "pcb:silk_ref_missing", "pcb:hotloop_max_mm"}


def pcb_brief(spec) -> bool:
    """True when the brief asks for a board (a PCB metric in the requirements): then the PCB gates bind even if no layout was run."""
    return any(r.metric in PCB_METRICS for r in spec.requirements)


def conditional_ids() -> set[str]:
    return {r.id for r in ELEC if r.conditional}


def gate_requirements(spec) -> list[Requirement]:
    """Rules that bind the release gate. A rule whose metric was never measured is skipped (not applicable),
    except FEA convergence, which is required whenever a load case exists."""
    return [as_requirement(r) for r in rules_for(spec) if r.tier == "gate"]


def active_requirements(spec, measured_metrics: set[str]) -> list[Requirement]:
    """The stated requirements plus the process gates that bind this design."""
    mandatory_electronics = spec.discipline == "electronics"
    conditional = conditional_ids() if mandatory_electronics else set()
    needs_board = mandatory_electronics and pcb_brief(spec)
    return list(spec.requirements) + [
        r for r in gate_requirements(spec)
        if r.metric in measured_metrics or "@" in r.metric
        or (mandatory_electronics and r.id not in conditional)
        or (needs_board and r.id.startswith("E-PCB"))
    ]


def material_advisories(names, spec, have: dict) -> list[str]:
    """P-MAT-*: material-aware advice (assumed rules of thumb from the library notes; never blocks)."""
    from oresme.calc.materials import get_material
    out, hot = [], max([v for k, v in have.items() if k.startswith("max_temp_c@")] + [getattr(spec, "service_temp_c", None) or -273.0])
    for n in names:
        try:
            m = get_material(n)
        except KeyError:
            continue
        if m.process == "fdm" and m.tg_c is not None and 0 <= m.tg_c <= 70 and hot >= m.tg_c - 15:
            out.append(f"ADVICE P-MAT-1: {m.name} (Tg {m.tg_c:g} C) softens and creeps near {hot:.0f} C service/peak temperature; use PETG/ABS/ASA/PC or a metal [library, assumed]")
        elif m.tmax_c and hot > m.tmax_c * 0.8 and hot <= m.tmax_c:
            out.append(f"ADVICE P-MAT-1: {m.name} peak/service {hot:.0f} C is within 20 % of its max service temperature {m.tmax_c:g} C [library, assumed]")
        if m.name == "TPU":
            out.append("ADVICE P-MAT-2: TPU needs a direct-drive extruder, slow speeds (20-30 mm/s), little retraction, dry filament; linear FEA is invalid beyond tiny strain [printing.md, assumed]")
        if m.process == "fdm" and m.family == "plastic" and getattr(spec, "load_cases", None):
            out.append(f"ADVICE P-MAT-3: {m.name} creeps under sustained load: derate the safety factor (>= 2x) for long-term loads [assumed]")
        if m.name in ("PA12", "PA6-CF", "PC", "PEEK") and m.process == "fdm":
            out.append(f"ADVICE P-MAT-4: {m.name} is hygroscopic / high-temperature: dry the filament, enclosure and suitable hotend [vendor guides, assumed]")
        if m.name in ("Silicone", "EPDM"):
            out.append(f"ADVICE P-MAT-5: {m.name} is hyperelastic: linear FEA is not valid beyond small strain; treat results as indicative only")
    return list(dict.fromkeys(out))


def advisories(spec, measurements: list[Measurement], materials=None) -> list[str]:
    have = {m.metric: m.value for m in measurements}
    out = []
    for r in rules_for(spec):
        if r.tier != "advice" or r.metric not in have:
            continue
        if r.metric == "min_hole_diameter_mm" and have.get("hole_count", 0) == 0:
            continue   # 0 means "no holes", not a 0 mm hole
        if r.id.startswith("D-DET-A") and not (getattr(spec, "detail_objects", None) or have.get("solid_count", 1) >= 3):
            continue   # a single bracket or plate is allowed to be simple; detail advice needs a product-like design
        ok = as_requirement(r).satisfied_by(have[r.metric])
        if not ok:
            out.append(f"ADVICE {r.id}: {r.text} -> measured {have[r.metric]:.4g}{r.unit} [{r.source}]")
    if have.get("hole_count", 0) > 0 and "min_hole_diameter_mm" in have:
        from oresme.tools.standard_parts import hole_advice
        if (a := hole_advice(have["min_hole_diameter_mm"])):
            out.append("ADVICE P-STD-1: " + a)
    if process_for(spec.material) == "fdm" and have.get("hole_count", 0) > 0:
        out.append("ADVICE P-3D-8: printed holes come out ~2-4 % undersized (>= 0.1 mm): enlarge them in the model or ream after printing [mechanical.md #3, assumed]")
    if getattr(spec, "discipline", "mechanical") != "electronics":
        out += material_advisories(materials or [spec.material, *getattr(spec, "materials", {}).values()], spec, have)
    return out
