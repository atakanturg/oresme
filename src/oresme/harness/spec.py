"""Natural-language objective -> measurable Requirements, via any Provider."""
from __future__ import annotations

import json
import re

from oresme.providers.base import Message, Provider, ProviderError

from .requirements import Requirement

METRICS = {
    "volume_mm3": "mm3", "mass_g": "g", "bbox_x_mm": "mm", "bbox_y_mm": "mm", "bbox_z_mm": "mm",
    "solid_count": "", "is_valid": "", "hole_count": "", "min_hole_diameter_mm": "mm", "max_hole_diameter_mm": "mm",
    "min_wall_thickness_mm": "mm", "wall_thickness_p05_mm": "mm", "overhang_area_mm2": "mm2", "surface_area_mm2": "mm2",
    # per load case, written metric@LCID:
    "deflection_mm": "mm", "max_displacement_mm": "mm", "max_von_mises_mpa": "MPa", "safety_factor": "",
    "fea_deflection_change_pct": "%", "safety_factor_printed": "",
    # material / mass properties (CAD worker): assembly COM, inertia tensor about COM (g*mm^2), per-part metrics written metric@LABEL
    "com_x_mm": "mm", "com_y_mm": "mm", "com_z_mm": "mm", "inertia_xx_g_mm2": "g*mm2", "inertia_yy_g_mm2": "g*mm2", "inertia_zz_g_mm2": "g*mm2",
    "inertia_xy_g_mm2": "g*mm2", "inertia_xz_g_mm2": "g*mm2", "inertia_yz_g_mm2": "g*mm2", "part_mass_g": "g", "part_volume_mm3": "mm3",
    "part_bbox_x_mm": "mm", "part_bbox_y_mm": "mm", "part_bbox_z_mm": "mm",
    "material_service_margin_c": "C", "max_temp_margin_c": "C",
    # modal (written metric@MODALID, mode k as modal_freq_hz@ID:k), buckling (metric@LCID), thermal (metric@TCID):
    "first_mode_hz": "Hz", "modal_freq_hz": "Hz", "modal_change_pct": "%", "buckling_factor": "", "buckling_change_pct": "%",
    "max_temp_c": "C", "thermal_resistance_k_per_w": "K/W", "thermal_change_pct": "%",
    "probe_ok": "", "probe_value": "",   # requirement-derived geometry probes (tools/probes.py), written metric@PROBEID; probe_ok is 1/0, probe_value the number behind it (mm / count / fraction)
    "through_holes_z": "", "max_interference_mm3": "mm3", "min_gap_mm": "mm",
    "convexity_ratio": "", "asm_interference_mm3": "mm3", "asm_min_gap_mm": "mm",
    # assembly intelligence (tools/assembly.py; geometry-derived, calculated): mates solved from the design's declared mates, assembly-by-disassembly planning
    "mate_dof_unconstrained": "", "mate_dof_nonspin": "", "mates_redundant": "", "mates_conflicting": "",
    "trapped_parts": "", "assembly_parts": "", "assembly_steps": "", "assembly_orientation_changes": "", "assembly_fastener_types": "",
    "assembly_fastener_count": "", "assembly_tool_count": "", "assembly_group_moves": "", "assembly_nongravity_insertions": "",
    # detail / realism QUALITY HEURISTICS (tools/detail.py); never correctness claims
    "detail_score": "", "detail_distinct_parts": "", "detail_face_count": "", "detail_round_chamfer_faces": "", "detail_round_chamfer_ratio": "",
    "detail_curved_face_ratio": "", "detail_hole_count": "", "detail_material_count": "", "detail_slab_count": "", "detail_slab_fraction": "",
    "detail_near_slab_count": "", "detail_bbox_fill_mean": "", "detail_components_expected": "", "detail_components_found": "",
    "detail_components_missing": "", "detail_components_found_fraction": "",
    # joint / articulation screens (tools/joints.py; geometric heuristics, not proof of function)
    "joint_count": "", "joint_pin_engaged": "", "joint_pin_missing": "", "fused_joint_count": "", "joint_origin_far_count": "", "joint_clearance_min_mm": "mm",
    "joint_clearance_max_mm": "mm", "assembly_connected_components": "", "slender_part_ratio_min": "", "palm_finger_length_ratio": "",
    "finger_sweep_interference_mm3": "mm3", "stability_margin_mm": "mm", "com_offset_mm": "mm", "fingertip_force_n": "N", "tendon_check_fail": "",
    # 3D printing (print_check / orient / slice tools); *_est are ASSUMED estimates and can never satisfy a requirement
    "support_fraction": "", "support_area_mm2": "mm2", "support_volume_mm3": "mm3", "longest_bridge_mm": "mm", "bed_contact_area_mm2": "mm2",
    "print_height_mm": "mm", "min_feature_mm": "mm", "min_gap_between_walls_mm": "mm", "mesh_watertight": "", "degenerate_faces": "",
    "printable_orientation_ok": "", "asmodeled_support_fraction": "", "asmodeled_bed_contact_mm2": "mm2", "asmodeled_longest_bridge_mm": "mm",
    "layer_load_alignment": "", "warp_risk": "", "print_time_min": "min", "filament_g": "g", "layer_count": "", "print_time_min_est": "min",
    "filament_g_est": "g",
    # per pair of labelled solids, written metric@A|B:
    "pair_interference_mm3": "mm3", "pair_gap_mm": "mm",
    # ISO 286 fit and 1-D stack-up (fit / stackup tools, calculated from harness-fixed or tool-given inputs); clearance < 0 is interference
    "fit_min_clearance_mm": "mm", "fit_max_clearance_mm": "mm", "stack_wc_min": "mm", "stack_wc_max": "mm",
    "stack_rss_3sigma_lo": "mm", "stack_rss_3sigma_hi": "mm", "stack_pct_out": "%",
    # actuators (size_motor, written metric@ACTUATORCASEID; calculated) and robot poses (robot_check, metric@POSEID; payload_ok/torque/reach
    # calculated, sim_* and tip_deflection_mm simulated by MuJoCo with rigid links). margin = available / (required * safety), >= 1 passes
    "motor_torque_margin": "", "motor_speed_margin": "", "motor_thermal_ok": "",
    # mechanism motion sweeps (mechanism_check, written metric@MOTIONCASEID): geometric booleans on rigid bodies / loop-closure solve (calculated), MuJoCo (simulated)
    "motion_max_interference_mm3": "mm3", "motion_min_gap_mm": "mm", "achieved_range": "deg|mm", "motion_envelope_x_mm": "mm", "motion_envelope_y_mm": "mm",
    "motion_envelope_z_mm": "mm", "tip_travel_mm": "mm", "output_angle_range_deg": "deg", "min_transmission_angle_deg": "deg", "mechanical_advantage_min": "",
    "singularity_flag": "", "closure_feasible_fraction": "", "mech_anchor_error_mm": "mm", "mech_pivot_error_mm": "mm", "gear_ratio": "", "output_speed_rpm": "rpm", "output_torque_nm": "N.m",
    "sim_motion_peak_torque_nm": "N.m", "sim_time_to_move_s": "s",
    # motion extensions (MotionCase.extra; calculated unless sim_): swept volume / clearance over the whole sweep, cam-follower, joint-space trajectory with collision check
    "swept_volume_mm3": "mm3", "sweep_min_clearance_mm": "mm", "cam_max_pressure_angle_deg": "deg", "cam_min_curvature_radius_mm": "mm", "follower_stroke_mm": "mm",
    "traj_duration_s": "s", "traj_collision_free": "", "traj_first_collision_t_s": "s", "traj_peak_speed": "deg/s|mm/s",
    # manufacturing DFM (tools/mfg.py; *_est are ASSUMED process estimates and flat_*_mm uses an assumed K-factor unless the spec gives one)
    "cnc_unreachable_fraction": "", "cnc_unreachable_all_fraction": "", "cnc_setups": "", "min_internal_radius_mm": "mm", "drill_depth_ratio_max": "",
    "pocket_depth_ratio_max": "", "thread_hole_count": "", "cnc_time_min_est": "min", "cnc_cost_usd_est": "USD",
    "sheet_thickness_mm": "mm", "sheet_constant_fraction": "", "sheet_nonstandard": "", "bend_count": "", "bend_radius_ratio_min": "", "flat_length_mm": "mm",
    "flat_width_mm": "mm", "sm_hole_edge_ratio_min": "", "sm_hole_bend_ratio_min": "", "sm_flange_min_ratio": "",
    "min_draft_deg": "deg", "draft_under1_fraction": "", "undercut_count": "", "undercut_fraction": "", "wall_ratio": "", "wall_thickness_p95_mm": "mm", "rib_wall_ratio": "",
    "joint_torque_nm": "N.m", "reach_mm": "mm", "payload_ok": "", "sim_peak_joint_torque_nm": "N.m", "tip_deflection_mm": "mm", "sim_stable": "",
    # robot motion extensions (PoseCase.extra): Monte-Carlo workspace volume, Jacobian conditioning, gravity-hold margin (worst over the workspace), trajectory inverse dynamics
    "workspace_volume_m3": "m3", "jacobian_cond_max": "", "manipulability_min": "m", "near_singular_fraction": "", "gravity_hold_margin_min": "", "gravity_hold_torque_nm": "N.m",
    "joint_peak_torque_nm": "N.m", "joint_peak_speed_deg_s": "deg/s", "joint_peak_accel_deg_s2": "deg/s2", "sim_inverse_torque_peak_nm": "N.m", "path_duration_s": "s", "path_collision_free": "",
    # legged balance (tools/balance.py via PoseCase.extra["balance"]; calculated): COM-projection / ZMP distance to the support-polygon edge (m, < 0 = outside), peak static joint torque / joint rating
    "static_stability_margin": "m", "zmp_margin": "m", "torque_saturation_ratio": "",
    # structural frames (set_frame + frame_check; beam-element solver, written metric@FRAMECASEID except mass/count/length): simulated on assumed catalogue sections
    "frame_max_deflection_mm": "mm", "frame_max_stress_mpa": "MPa", "frame_sf": "", "frame_buckling_factor": "", "frame_first_mode_hz": "Hz",
    "frame_mass_g": "g", "member_count": "", "frame_total_length_mm": "mm",
}
PER_ACTUATOR = {"motor_torque_margin", "motor_speed_margin", "motor_thermal_ok"}   # case = ActuatorCase id
PER_MOTION = {"motion_max_interference_mm3", "motion_min_gap_mm", "achieved_range", "motion_envelope_x_mm", "motion_envelope_y_mm", "motion_envelope_z_mm",
              "tip_travel_mm", "output_angle_range_deg", "min_transmission_angle_deg", "mechanical_advantage_min", "singularity_flag", "closure_feasible_fraction", "mech_anchor_error_mm", "mech_pivot_error_mm",
              "gear_ratio", "output_speed_rpm", "output_torque_nm", "sim_motion_peak_torque_nm", "sim_time_to_move_s",
              "swept_volume_mm3", "sweep_min_clearance_mm", "cam_max_pressure_angle_deg", "cam_min_curvature_radius_mm", "follower_stroke_mm",
              "traj_duration_s", "traj_collision_free", "traj_first_collision_t_s", "traj_peak_speed"}   # case = MotionCase id
PER_POSE = {"joint_torque_nm", "reach_mm", "payload_ok", "sim_peak_joint_torque_nm", "tip_deflection_mm", "sim_stable",
            "workspace_volume_m3", "jacobian_cond_max", "manipulability_min", "near_singular_fraction", "gravity_hold_margin_min", "gravity_hold_torque_nm",
            "joint_peak_torque_nm", "joint_peak_speed_deg_s", "joint_peak_accel_deg_s2", "sim_inverse_torque_peak_nm", "path_duration_s", "path_collision_free",
            "static_stability_margin", "zmp_margin", "torque_saturation_ratio"}   # case = PoseCase id
PER_FRAME = {"frame_max_deflection_mm", "frame_max_stress_mpa", "frame_sf", "frame_buckling_factor", "frame_first_mode_hz"}   # case = FrameCase id
PER_PROBE = {"probe_ok", "probe_value"}   # case = harness-owned probe id (spec.probes; synthesized by code from the requirement text, never authored by the agent)
PER_PAIR = {"pair_interference_mm3", "pair_gap_mm"}
PER_LOAD_CASE = {"deflection_mm", "max_displacement_mm", "max_von_mises_mpa", "safety_factor", "fea_deflection_change_pct", "safety_factor_printed"}
PER_PART = {"part_mass_g", "part_volume_mm3", "part_bbox_x_mm", "part_bbox_y_mm", "part_bbox_z_mm"}   # written metric@LABEL of a labelled solid
PER_MODAL = {"first_mode_hz", "modal_freq_hz", "modal_change_pct"}          # case = ModalCase id (modal_freq_hz also takes ID:k)
PER_BUCKLING = {"buckling_factor", "buckling_change_pct"}                  # case = a LoadCase id listed in buckling_cases
PER_THERMAL = {"max_temp_c", "thermal_resistance_k_per_w", "thermal_change_pct", "max_temp_margin_c"}  # case = ThermalCase id
# machine-element check cases (calc/machine.py via machine_check; CALCULATED textbook formulas, loads/grades/materials fixed by the spec MachineCase):
MACHINE_METRICS = {
    "safety_factor_spring": "", "spring_sf_fatigue": "", "spring_rate_n_mm": "N/mm", "spring_stress_mpa": "MPa", "spring_solid_ok": "", "spring_buckling_ok": "", "spring_surge_hz": "Hz",
    "bolt_sf_separation": "", "bolt_sf_yield": "", "bolt_sf_fatigue": "", "bolt_sf_strip": "", "bolt_sf_slip": "", "bolt_preload_n": "N",
    "bearing_l10_h": "h", "bearing_equivalent_load_n": "N", "bearing_p_over_c": "",
    "shaft_sf": "", "shaft_sf_gerber": "", "shaft_sf_static": "",
    "gear_bending_sf": "", "gear_contact_sf": "", "gear_contact_ratio": "", "gear_undercut_ok": "",
    "beam_deflection_mm": "mm", "beam_stress_mpa": "MPa", "beam_safety_factor": "", "column_buckling_sf": "",
    "pressfit_torque_sf": "", "pressfit_hub_sf": "", "pressfit_pressure_mpa": "MPa"}
METRICS.update(MACHINE_METRICS)
PER_MACHINE = set(MACHINE_METRICS)   # case = MachineCase id (written metric@ID)

PROMPT = f"""Convert the engineering objective into measurable requirements for a single CAD part.
Use ONLY these metrics (units fixed): {json.dumps(METRICS)}.
Always include is_valid == 1 and solid_count == 1 unless the objective says otherwise.
Dimensions in millimetres. Use tolerance for "==" requirements (default 0.1 mm).
Do not invent numbers the user did not imply; if unspecified, omit the requirement.
Reply with ONLY a JSON array of objects:
{{"id":"R1","text":"...","metric":"...","comparator":"<=|>=|<|>|==","target":0,"tolerance":0}}"""


def extract_json(text: str):
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ProviderError(f"no JSON array in reply: {text[:200]}")
    return json.loads(m.group(0))


def specify(objective: str, provider: Provider) -> list[Requirement]:
    reply = provider.complete([Message("system", PROMPT), Message("user", objective)]).text
    reqs = []
    for d in extract_json(reply):
        if d["metric"] not in METRICS:
            raise ProviderError(f"model used unsupported metric {d['metric']!r}")
        reqs.append(Requirement(d["id"], d["text"], d["metric"], d["comparator"], float(d["target"]),
                                METRICS[d["metric"]], float(d.get("tolerance", 0))))
    return reqs


# ---- full project specification (owned by the harness, not editable by the design agent) ----
from dataclasses import dataclass, field  # noqa: E402

from oresme.calc.materials import MATERIALS  # noqa: E402

from .requirements import Requirement as _R  # noqa: E402,F401


@dataclass(frozen=True)
class LoadCase:
    id: str
    fixed: list[dict]                       # [{"axis","side","value","tol"}]
    loads: list[dict]                       # [{"axis","side","value","tol","force":[fx,fy,fz]}] force in N
    description: str = ""
    part: str | None = None                 # isolate exactly this labelled solid before FEA; useful for moving assemblies


@dataclass(frozen=True)
class FrameCase:
    """Harness-owned structural-frame case (the agent chooses geometry/profiles only). supports [{region | node, "fix": pinned|fixed|roller|[ux..rz]}], loads
    [{region, "force":[fx,fy,fz] | "mass_kg", "mode":"line"|"nodes"}], region = {"axis","side":min|max|value,"value","tol"} over the frame's NODES (loads in "line" mode spread
    along the members lying in the region, e.g. a plate on the top rails). self_weight adds member weight; k_buckling = effective length factor."""
    id: str
    supports: list = field(default_factory=list)
    loads: list = field(default_factory=list)
    self_weight: bool = True
    k_buckling: float = 1.0
    description: str = ""


def frame_case_from_dict(c: dict) -> FrameCase:
    return FrameCase(c["id"], list(c.get("supports") or []), list(c.get("loads") or []), bool(c.get("self_weight", True)), float(c.get("k_buckling", 1.0)), c.get("description", ""))


@dataclass(frozen=True)
class ModalCase:
    """Harness-owned modal request: fixed regions as in LoadCase; first n_modes natural frequencies."""
    id: str
    fixed: list[dict]
    n_modes: int = 3
    description: str = ""


@dataclass(frozen=True)
class ThermalCase:
    """Harness-owned steady thermal case. fixed_temp [{region.., "temp_c"}]; heat [{region.. | "volume":true, "power_w"}];
    convection [{region.. | "all":true, "h" (W/m2K), "ambient_c"}]. Region = {"axis","side","value","tol"} as in LoadCase."""
    id: str
    fixed_temp: list[dict] = field(default_factory=list)
    heat: list[dict] = field(default_factory=list)
    convection: list[dict] = field(default_factory=list)
    ambient_c: float = 25.0
    conductivity_w_mk: float | None = None   # override of the handbook value for the material
    description: str = ""


@dataclass(frozen=True)
class MachineCase:
    """Harness-owned machine-element check (calc/machine.py). kind = spring|bolt|bearing|shaft|gear|beam|column|pressfit; `loads` hold everything the user stated
    (forces, speeds, size, grade, required life...) and OVERRIDE the agent's `design` inputs in the machine_check tool; the agent supplies only design choices."""
    id: str
    kind: str
    loads: dict
    description: str = ""


@dataclass(frozen=True)
class ActuatorCase:
    """Harness-owned actuator duty: load {mass_kg, speed_mm_s, accel_mm_s2, vertical, friction_coeff, safety, drive:{type leadscrew|belt,...}}.
    `motor` = a motor-DB id or family (e.g. "nema17"); with a family the agent may pick any member, never change the load, speed or drive."""
    id: str
    motor: str
    load: dict
    description: str = ""


@dataclass(frozen=True)
class PoseCase:
    """Harness-owned robot pose/payload: joints {name: deg|mm} (empty = worst case among seeded workspace samples reaching reach_mm),
    payload_kg at the tip, reach_mm target, optional torque_limit_nm (overrides the agent's joint torque_max_nm) and kp_nm_rad."""
    id: str
    payload_kg: float = 0.0
    joints: dict = field(default_factory=dict)
    reach_mm: float | None = None
    torque_limit_nm: float | None = None
    kp_nm_rad: float | None = None
    description: str = ""
    extra: dict = field(default_factory=dict)     # spec-owned motion extras: {"workspace": true|{n,voxel_m}, "jacobian": {"poses":[{joint:deg}], "kind"}, "gravity_hold": true|{poses},
                                                  #  "trajectory": {"waypoints":[{joint:deg|mm}], "vmax","amax","jmax","profile","mode","fixtures":bool}}


@dataclass(frozen=True)
class MotionCase:
    """Harness-owned motion sweep of the design's declared MECH. `joint` = joint driven through `range` (deg | mm; the required travel);
    `output` = joint whose swing/ratio is reported (loop mechanisms, gear trains); with `output` and no `joint` the declared drive joint is swept over
    `range` (full declared range if empty). steps, tol_mm3 (interference tolerance), track {label, point}, payload_kg, dynamic (MuJoCo run), time_s,
    torque_limit_nm, drive_speed_rpm, drive_torque_nm, efficiency are spec-owned: the agent cannot change them."""
    id: str
    joint: str | None = None
    output: str | None = None
    range: tuple = ()
    steps: int = 12
    tol_mm3: float = 0.5
    track: dict = field(default_factory=dict)
    payload_kg: float = 0.0
    dynamic: bool = False
    time_s: float = 1.0
    torque_limit_nm: float | None = None
    drive_speed_rpm: float | None = None
    drive_torque_nm: float | None = None
    efficiency: float = 1.0
    pivots: dict = field(default_factory=dict)      # {joint name: [x,y,z]} fixed pivot positions the design must use (mech_pivot_error_mm)
    description: str = ""
    extra: dict = field(default_factory=dict)       # {"swept_volume": true|{pitch_mm,labels}, "clearance": true, "cam": {lift, base_radius_mm, roller_radius_mm, offset_mm, program, motion},
                                                    #  "trajectory": {"waypoints":[{joint:v}], "vmax","amax","jmax","profile","mode"}}

    def worker_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("joint", "output", "steps", "tol_mm3", "track", "payload_kg", "dynamic", "time_s", "torque_limit_nm",
                                           "drive_speed_rpm", "drive_torque_nm", "efficiency", "pivots", "extra")}
        d["range"] = list(self.range) if self.range else None
        return {k: v for k, v in d.items() if v not in (None, {}, 0, 0.0, False) or k in ("steps", "efficiency")}


def motion_case_from_dict(c: dict) -> MotionCase:
    f = lambda k: None if c.get(k) is None else float(c[k])   # noqa: E731
    return MotionCase(c["id"], c.get("joint"), c.get("output"), tuple(float(x) for x in (c.get("range") or ())), int(c.get("steps", 12)),
                      float(c.get("tol_mm3", 0.5)), dict(c.get("track") or {}), float(c.get("payload_kg", 0)), bool(c.get("dynamic", False)),
                      float(c.get("time_s", 1.0)), f("torque_limit_nm"), f("drive_speed_rpm"), f("drive_torque_nm"), float(c.get("efficiency", 1.0)), dict(c.get("pivots") or {}), c.get("description", ""), dict(c.get("extra") or {}))


_MACHINE_KINDS = ("spring", "bolt", "bearing", "shaft", "gear", "beam", "column", "pressfit")


def machine_case_from_dict(c: dict) -> MachineCase:
    return MachineCase(c["id"], c["kind"], dict(c.get("loads") or {}), c.get("description", ""))


def actuator_case_from_dict(c: dict) -> ActuatorCase:
    return ActuatorCase(c["id"], c.get("motor", "nema17"), dict(c.get("load") or {}), c.get("description", ""))


def pose_case_from_dict(c: dict) -> PoseCase:
    f = lambda k: None if c.get(k) is None else float(c[k])   # noqa: E731
    return PoseCase(c["id"], float(c.get("payload_kg", 0)), dict(c.get("joints") or {}), f("reach_mm"), f("torque_limit_nm"), f("kp_nm_rad"), c.get("description", ""), dict(c.get("extra") or {}))


def modal_case_from_dict(c: dict) -> ModalCase:
    return ModalCase(c["id"], c.get("fixed", []), int(c.get("n_modes", 3)), c.get("description", ""))


def thermal_case_from_dict(c: dict) -> ThermalCase:
    k = c.get("conductivity_w_mk")
    return ThermalCase(c["id"], c.get("fixed_temp", []), c.get("heat", []), c.get("convection", []), float(c.get("ambient_c", 25.0)),
                       None if k is None else float(k), c.get("description", ""))


def case_ids_ok(base: str, lc: str, lc_ids, spec_ids: dict) -> bool | None:
    """None if `base` is not a per-case metric of the modal/buckling/thermal family, else whether the case id exists."""
    for names, key in ((PER_MODAL, "modal"), (PER_BUCKLING, "buckling"), (PER_THERMAL, "thermal"), (PER_ACTUATOR, "actuator"), (PER_MACHINE, "machine"), (PER_POSE, "pose"), (PER_MOTION, "motion"), (PER_FRAME, "frame"), (PER_PROBE, "probe")):
        if base in names:
            return lc.split(":")[0] in spec_ids.get(key, set())
    return None


@dataclass
class ProjectSpec:
    objective: str
    material: str
    requirements: list[Requirement]
    load_cases: list[LoadCase] = field(default_factory=list)
    frame_note: str = ""
    discipline: str = "mechanical"
    motion: dict | None = None   # harness-owned kinematic check, e.g. {'centers': [[0,0],[60,0]], 'teeth': [20,40]}
    features: list = field(default_factory=list)   # interface features the part must have (harness-owned)
    sim: dict | None = None   # electronics: harness-owned fixture {fixture, analysis, probes}; the agent cannot change it
    fea_mesh_size: float = 3.0   # fixed by the spec so the design agent cannot tune its own stress numbers
    manual_checks: list = field(default_factory=list)   # [{"text","reason"}] stated needs no tool can measure (never gated)
    fixtures: list = field(default_factory=list)   # harness-owned parts the design must fit: [{"name","step","pos":[x,y,z]}]
    modal_cases: list = field(default_factory=list)      # [ModalCase]
    thermal_cases: list = field(default_factory=list)    # [ThermalCase]
    buckling_cases: list = field(default_factory=list)   # ids of load_cases whose (compressive) loads are scaled to buckling
    supports_allowed: bool = True   # False: bridges/overhangs become hard gates (spec words like "without supports")
    fits: list = field(default_factory=list)     # harness-owned ISO 286 fits [{"id","nominal","fit":"H7/g6"}]; the agent cannot change them
    materials: dict = field(default_factory=dict)   # harness-owned per-part materials {solid label: material}; unlisted solids use `material`
    agent_chooses_material: dict = field(default_factory=dict)   # {solid label or "*": [candidate materials]}: ONLY these may be set by the agent (set_materials)
    service_temp_c: float | None = None   # stated service temperature ("survives 80 C in a car"): gate on the materials' max service temp
    stacks: list = field(default_factory=list)   # harness-owned stack-ups [{"id","dims":[{"name","nominal","tol","sign"}],"limit_lo","limit_hi"}]
    actuator_cases: list = field(default_factory=list)   # [ActuatorCase]
    pose_cases: list = field(default_factory=list)       # [PoseCase]
    motion_cases: list = field(default_factory=list)     # [MotionCase] harness-run sweeps of the design's declared MECH
    frame_cases: list = field(default_factory=list)      # [FrameCase] harness-owned supports/loads for the agent's frame (set_frame / frame_check)
    machine_cases: list = field(default_factory=list)    # [MachineCase] spring/bolt/bearing/shaft/gear/beam/... checks with harness-fixed loads
    probes: list = field(default_factory=list)           # [dict] harness-owned geometry probes derived from requirement text (tools/probes.py)
    process: str = ""            # harness-owned manufacturing process: "" (inferred: metal -> cnc), cnc, sheet_metal, injection_mold, cast
    cutter_dia_mm: float | None = None      # CNC: smallest cutter the shop may use; internal corner radius must be >= half of it (gate)
    draft_deg: float | None = None          # mould/cast: minimum wall draft required by the spec (gate when process is explicit)
    sheet_thickness_mm: float | None = None  # sheet metal: stated gauge (gate +-0.05 mm)
    k_factor: float | None = None            # sheet metal: supplier K-factor (else the flat length is labelled assumed)
    detail_min: float | None = None          # optional HARD gate on the detail_score heuristic (set by the intent compiler for vague/showpiece prompts)
    detail_min_parts: int = 0                # with detail_min: minimum number of solids for the object class
    joints_gate: bool = False                # gate the tools/joints.py screens (set for articulated print classes: hand, arm, print-in-place)
    playbook: dict = field(default_factory=dict)         # approach playbook (harness/playbook.py): {"classes":[...],"concept":bool,"refine":bool}; empty = off
    detail_objects: list = field(default_factory=list)   # defaults.json object classes whose component checklist applies (advice even without a gate)


PROJECT_PROMPT = f"""Convert the engineering objective into a verification spec for ONE physical part.
Reply with ONLY a JSON object:
{{"material": one of {sorted(MATERIALS)} (default "PLA" if unstated),
 "supports_allowed": false only if the objective says no supports / support-free print (default true),
 "process": "" | "cnc" | "sheet_metal" | "injection_mold" | "cast" (only when the objective names it: "machinable on a 3-axis mill" -> cnc, "laser-cut and bent from 2 mm steel" -> sheet_metal with "sheet_thickness_mm": 2, "injection moldable in ABS with 1.5 degree draft" -> injection_mold with "draft_deg": 1.5; "cutter_dia_mm" only if a cutter size is stated; default ""),
 "frame_note": "plain statement of the coordinate frame the part must use (Z up; where supports/loads are)",
 "load_cases": [{{"id":"LC1","description":"...","part":"optional exact solid label for a part-only screening case",
    "fixed":[{{"axis":"x","side":"min"}}],
    "loads":[{{"axis":"x","side":"max","force":[0,0,-20]}}]}}],
 "features": [{{"id":"H1","x":5,"y":5,"d":3.4,"tol":0.3,"axis":"z"}}],
 "requirements": [{{"id":"R1","text":"...","metric":"...","comparator":"<=|>=|<|>|==","target":0,"tolerance":0}}],
 "manual_checks": [{{"text":"a need that no listed metric can measure"}}],
 "fits": [{{"id":"F1","nominal":25,"fit":"H7/g6"}}],
 "actuator_cases": [{{"id":"A1","motor":"nema17","load":{{"mass_kg":2,"speed_mm_s":100,"vertical":true,"drive":{{"type":"leadscrew","lead_mm":8}}}}}}],
 "pose_cases": [{{"id":"P1","payload_kg":0.5,"reach_mm":300}}],
 "machine_cases": [{{"id":"B1","kind":"bolt","loads":{{"size":"M6","grade":"8.8","P_max_N":2000}}}}],
 "motion_cases": [{{"id":"M1","joint":"lid_hinge","range":[0,110]}}],
 "stacks": [{{"id":"S1","dims":[{{"name":"housing","nominal":40,"tol":0.1,"sign":1}},{{"name":"shaft","nominal":39.8,"tol":0.05,"sign":-1}}],"limit_lo":0,"limit_hi":0.4}}]}}
Rules:
- Frames (extrusion 2020/3030/4040, steel tube/angle/beam weldments, trusses): the CASES are yours to define, the agent only picks geometry and profiles.
  "a 600 mm cube frame carrying a 20 kg plate on top, deflection < 1 mm" -> "frame_cases":[{{"id":"F1","supports":[{{"axis":"z","side":"min","fix":"pinned"}}],
  "loads":[{{"axis":"z","side":"max","mass_kg":20,"mode":"line"}}],"self_weight":true}}] plus frame_max_deflection_mm@F1 <= 1 (metrics {sorted(PER_FRAME)}; frame_mass_g, member_count,
  frame_total_length_mm have no case suffix; a frame is many solids, so do NOT require solid_count == 1) and bbox_x/y/z_mm bounds for the stated size. Add frame_sf@F1 >= factor, frame_buckling_factor@F1 >= factor, frame_first_mode_hz@F1 >= f only when stated.
- ONLY the listed metrics (plus feature_<id> for ids you define in "features") can be measured. Never invent a metric
  name (e.g. "through_hole", "fits_board", "snap_fit_ok"). Anything you cannot express with them goes in "manual_checks"
  as plain text; it is shown to the user as not verified by software.
- Holes: a count -> hole_count; hole size -> min_hole_diameter_mm / max_hole_diameter_mm. A hole at a specific place:
  add a "features" entry {{"id","x","y","d","tol","axis"}} (a through-hole of diameter d, axis z by default) with x,y measured
  from the MIN corner of the part's bounding box, in mm, plus a requirement feature_<id> == 1 (metric "feature_H1").
  Only give positions the objective states or clearly implies; otherwise use hole_count and diameters, or manual_checks.
- "features" and "manual_checks" may be empty lists.
- 3D printing words become requirements (metrics measured by print_check/orient/slice): "printable without supports" -> supports_allowed false AND
  support_fraction <= 0.02 (best orientation) [or asmodeled_support_fraction <= 0.02 if it must print in its modeled pose] AND longest_bridge_mm <= 10;
  "prints flat on the bed" / "sits flat" -> asmodeled_bed_contact_mm2 >= (a stated or implied area) and asmodeled_support_fraction <= 0.02;
  "printable" / "prints cleanly" -> printable_orientation_ok == 1; "under 3 hours" -> print_time_min <= 180 (REAL slicer time, needs the slice tool);
  "uses less than 50 g of filament" -> filament_g <= 50; "watertight / valid mesh" -> mesh_watertight == 1. Do not use the *_est metrics.
- Manufacturing words set the harness-owned "process" (never a requirement the model could game): "machinable on a 3-axis mill" -> process cnc
  (+ cutter_dia_mm if a cutter is stated); "laser-cut and bent from 2 mm steel" -> sheet_metal + sheet_thickness_mm 2 (material steel); "injection moldable in ABS
  with 1.5 degree draft" -> injection_mold + draft_deg 1.5; "cast" -> cast. Tools measure DFM metrics (cnc_unreachable_all_fraction, min_internal_radius_mm,
  drill_depth_ratio_max, bend_radius_ratio_min, min_draft_deg, undercut_count, wall_ratio, ...); add a requirement only for a limit the objective states.
- Metrics (fixed units): {json.dumps(METRICS)}.
- Per-load-case metrics ({sorted(PER_LOAD_CASE)}) MUST be written metric@LCID, e.g. deflection_mm@LC1.
- Dynamics / buckling / thermal needs: the CASES are yours to define here (the design agent can never add or edit them).
  "first resonance above 200 Hz" -> "modal_cases":[{{"id":"M1","n_modes":3,"fixed":[{{"axis":"x","side":"min"}}]}}] and first_mode_hz@M1 >= 200
  (mode k: modal_freq_hz@M1:k; metrics {sorted(PER_MODAL)}). "buckling factor >= 3" -> a load_case with the compressive load, its id in
  "buckling_cases":["LC1"], and buckling_factor@LC1 >= 3 (metrics {sorted(PER_BUCKLING)}).
  "chip stays under 85 C at 2 W with natural convection" -> "thermal_cases":[{{"id":"T1","ambient_c":25,
  "heat":[{{"axis":"z","side":"max","power_w":2}}],"convection":[{{"all":true,"h":10,"ambient_c":25}}],"fixed_temp":[]}}] and max_temp_c@T1 <= 85
  (metrics {sorted(PER_THERMAL)}; h is W/m2K, natural convection in air is ~5-15, forced 25-100; only state h/power/ambient the objective gives
  or implies, otherwise use manual_checks). Thermal results are SIMULATED under constant h with no radiation.
- For multi-part assemblies (a Compound of solids labelled via .label), asm_interference_mm3 (<=0 for no overlap), asm_min_gap_mm, and per pair
  {sorted(PER_PAIR)} written metric@A|B (e.g. pair_gap_mm@lid|base >= 0.2 for a clearance fit). Parts that must touch have gap 0.
- Assembly intelligence (multi-part designs built with A.Assembly; CALCULATED from the geometry, no case definitions needed): "must be assemblable" / "no trapped parts" ->
  trapped_parts == 0; "assembles in N steps or fewer" -> assembly_steps <= N; "no more than 3 fastener sizes" -> assembly_fastener_types <= 3; "one tool" -> assembly_tool_count <= 1;
  "assembled from one side" -> assembly_orientation_changes == 0; "fully constrained by mates" -> mate_dof_unconstrained == 0 (spins of bearings/shafts count: use mate_dof_nonspin == 0
  when only rotation about their own axes is allowed), mates_conflicting == 0. Only state limits the objective gives.
- Shape words: a slab can satisfy mass/stress limits yet not be the shape asked for. For "L-bracket", "U-channel", "frame", "enclosure" etc.
  add convexity_ratio (volume / convex-hull volume; ~1 for blocks and plates, an L-bracket is typically <= 0.75, hollow/open shapes lower) and
  overall bbox_x/y/z_mm bounds the objective states or clearly implies (e.g. a bracket's leg height). Only when the objective gives no usable dimension, use manual_checks.
- Regions are planar part faces: axis x|y|z and side "min"|"max" of the part's bounding box. Forces are in newtons,
  total over the region. Only include load cases when the objective involves loads; otherwise "load_cases": [].
- A moving or clearance-separated assembly cannot be treated as bonded for FEA. If the objective is a load screen on one named printed component,
  use load_cases[].part with that exact solid label. The harness isolates that solid and excludes all other parts; this is an idealized part-only boundary
  condition and must not be described as hinge/contact, assembly load transfer, actuator, or grasp validation. Without "part", the full assembly is analyzed
  and disconnected bodies fail closed as floating.
- If a load case exists, add safety_factor@ID >= the stated factor (default 2 only if the objective says it must be safe/strong).
- Fits and stack-ups: "sliding fit H7/g6 on 25 mm" -> a "fits" entry (hole-basis ISO 286 code, nominal mm) and requirements on fit_min_clearance_mm
  (>= 0 for clearance fits, < 0 for interference) / fit_max_clearance_mm. "stack-up within +/-0.2 mm" or an end-play window -> a "stacks" entry giving ONLY the
  dimension chain the objective states (sign +1 adds, -1 subtracts, tol = +/- mm) and limit_lo/limit_hi, plus requirements on stack_wc_min >= limit_lo,
  stack_wc_max <= limit_hi (worst case), stack_rss_3sigma_lo/hi (statistical) or stack_pct_out <= a percentage. Both lists may be empty; never invent dimensions.
- Motors and robot arms (the cases are yours to define; the design agent can never change loads, speeds, payloads or poses): "NEMA17 must lift 2 kg at 100 mm/s"
  -> an "actuator_cases" entry {{"id","motor":"nema17" (a family or a motor id),"load":{{"mass_kg","speed_mm_s","accel_mm_s2"?,"vertical":true|false,"safety"?,
  "drive":{{"type":"leadscrew","lead_mm"}} or {{"type":"belt","pulley_radius_mm"}}}}}} plus motor_torque_margin@A1 >= 1 and motor_speed_margin@A1 >= 1
  (metrics {sorted(PER_ACTUATOR)}). "arm reaches 300 mm holding 0.5 kg" -> a "pose_cases" entry {{"id":"P1","payload_kg":0.5,"reach_mm":300}} (optional "joints":
  {{name: deg}} for a fixed pose, "torque_limit_nm") plus reach_mm@P1 >= 300 and payload_ok@P1 == 1 (metrics {sorted(PER_POSE)}). Only state numbers the objective gives.
- Machine elements (springs, bolts, bearings, shafts, gears, beams, columns, press fits; CALCULATED textbook formulas, cases are yours, the agent only supplies design choices):
  a "machine_cases" entry {{"id","kind":"spring|bolt|bearing|shaft|gear|beam|column|pressfit","loads":{{...ONLY numbers/sizes/grades the objective states, mm N MPa N.m rpm...}}}}.
  "bolt must not separate under 2 kN with M6 8.8" -> {{"id":"B1","kind":"bolt","loads":{{"size":"M6","grade":"8.8","P_max_N":2000}}}} plus bolt_sf_separation@B1 >= 1 (also bolt_sf_yield, bolt_sf_fatigue,
  bolt_sf_strip); "spring must carry 50 N with 10 mm travel" -> {{"id":"S1","kind":"spring","loads":{{"F_max_N":50,"travel_mm":10}}}} plus safety_factor_spring@S1 >= 1.2, spring_solid_ok@S1 == 1,
  spring_buckling_ok@S1 == 1, spring_rate_n_mm@S1 >= 5; "bearing life >= 5000 h at 600 rpm" -> {{"id":"R1","kind":"bearing","loads":{{"rpm":600,"Fr_N":<stated load>}}}} plus bearing_l10_h@R1 >= 5000
  (omit the case and use manual_checks if the radial load is not stated); shaft loads Ma_Nm/Tm_Nm -> shaft_sf@ID; spur gears torque_nm/rpm -> gear_bending_sf/gear_contact_sf@ID, gear_contact_ratio@ID >= 1.2;
  beam kind/W_N/L_mm -> beam_deflection_mm/beam_safety_factor@ID; column P_N/L_mm -> column_buckling_sf@ID; press fit T_required_nm -> pressfit_torque_sf@ID. Metrics {sorted(PER_MACHINE)}.
  Required safety factors are requirements on these metrics (typical: static 1.5-2, fatigue 1.5-2.5, separation 1.5-2, buckling 3). Never invent loads.
- Moving assemblies (the design declares a joint model MECH; the motion CASES are yours, the agent can never change ranges or tolerances): "lid opens 110 degrees without
  hitting the base" -> a "motion_cases" entry {{"id":"M1","joint":"<hinge joint name from the objective or 'hinge'>","range":[0,110]}} plus achieved_range@M1 >= 110 and
  motion_max_interference_mm3@M1 <= 0.5 (optionally motion_min_gap_mm@M1 >= a stated clearance); "piston stroke 30 mm" -> {{"id":"M1","joint":"piston","range":[0,30]}} with achieved_range@M1 >= 30;
  "four-bar output swings at least 60 degrees with transmission angle above 40" -> {{"id":"M1","output":"rocker","range":[0,360]}} plus output_angle_range_deg@M1 >= 60 and
  min_transmission_angle_deg@M1 >= 40 (optionally mechanical_advantage_min, singularity_flag@M1 == 0); a gear train "ratio 3:1" -> {{"id":"M1","output":"gear2"}} and gear_ratio@M1 (output/input speed), with
  "drive_speed_rpm"/"drive_torque_nm" to get output_speed_rpm/output_torque_nm; "payload"/"time to move" -> add "payload_kg","dynamic":true,"time_s" and sim_motion_peak_torque_nm@M1 / sim_time_to_move_s@M1
  (metrics {sorted(PER_MOTION)}; motion metrics are CALCULATED rigid-body geometry, dynamics SIMULATED). Only state numbers the objective gives; joint names the objective does not give go in manual_checks.
- Materials: "material" is the default for every solid. Only when the objective assigns materials to named parts of an assembly add
  "materials":{{"label":"material"}} (labels = the solids' labels); if it lets the designer choose (e.g. "pick a material for the lid") add
  "agent_chooses_material":{{"label":["cand1","cand2"]}} with 2+ candidates from the allowed list. "survives 80 C in a car"/"works at 80 C" -> "service_temp_c":80
  (a gate on the material's max service temperature) plus a thermal case only if heat sources are stated. "light and stiff" -> choose a stiff low-density
  material (e.g. Al6061-T6/CFRP-QI) and add mass_g / deflection_mm@LC bounds ONLY when numbers are stated, else manual_checks. "flexible"/"rubbery"/"soft" -> TPU or
  Silicone (linear FEA is invalid for large strain: add a manual_check). "food safe"/"biocompatible"/"skin contact"/"medical" -> ALWAYS a manual_check (no software verifies it).
  For a load case on a printed material add safety_factor_printed@ID >= the factor (layer-aware worst case) as well as safety_factor@ID. Assembly mass properties: mass_g,
  com_x_mm/com_y_mm/com_z_mm, inertia_xx_g_mm2.., part_mass_g@LABEL.
- Always include is_valid == 1 and solid_count == 1. Dimensions in mm. "==" needs a tolerance (default 0.1 mm).
- Do not invent numbers the objective does not imply; omit instead."""


# Electronics metrics (units for lab-authored specs; defined AFTER the prompts so the mechanical prompts do not list them). Harness-owned
# fixtures in spec.sim produce them (supply/ratings/stability/noise/THD/Monte-Carlo/temperature); wc:/mc:/temp: prefixed variants add :min/:max/:mean/:std.
ELEC_METRICS = {"pwr:efficiency_pct": "%", "pwr:ripple_mv": "mV", "pwr:ripple_rms_mv": "mV", "pwr:vout_mean_v": "V", "pwr:pin_w": "W", "pwr:pout_w": "W",
                "pwr:loss_w": "W", "pwr:step_undershoot_mv": "mV", "pwr:step_overshoot_mv": "mV", "pwr:step_settle_us": "us", "pwr:startup_overshoot_pct": "%",
                "pwr:startup_time_us": "us", "sweep:vout_min_v": "V", "sweep:vout_max_v": "V", "sweep:vout_dev_pct": "%", "stab:phase_margin_deg": "deg",
                "stab:gain_margin_db": "dB", "stab:crossover_hz": "Hz", "noise:onoise_uv": "uV", "noise:inoise_uv": "uV", "thd:thd_pct": "%",
                "rate_worst": "", "rate_policy": "", "rate:res": "", "rate:cap": "", "rate:ind": "", "rate:diode": "", "rate:bjt": "", "rate:fet": "", "rate:reg": "", "rate:ic": "",
                "pin_errors": "", "pin_warnings": "", "pin_rules_checked": "", "pin_rules_skipped": "",
                "fw_pin_conflicts": "", "fw_unavailable_functions": "", "usbc_cc_missing": "", "parallel_regs": "", "trace_width_short_count": "", "pcb:min_power_trace_margin": "", "pcb:footprint_value_bad": "", "pcb:silk_ref_missing": "", "pcb:hotloop_max_mm": "mm",
                "board_area_mm2": "mm2", "track_length_mm": "mm", "via_count": "", "longest_net_mm": "mm", "decap_max_mm": "mm", "decap_far_count": "",
                "connector_edge_mm": "mm"}
METRICS.update(ELEC_METRICS)


def _feature_ok(f) -> bool:
    try:
        return bool(str(f["id"])) and all(isinstance(float(f[k]), float) for k in ("x", "y", "d"))
    except (KeyError, TypeError, ValueError):
        return False


def specify_project(objective: str, provider: Provider, repair: bool = False) -> ProjectSpec:
    """repair=False: any unmeasurable requirement raises ProviderError (strict, original behaviour).
    repair=True: such requirements are moved to ProjectSpec.manual_checks instead (never gated, never silently dropped)."""
    reply = provider.complete([Message("system", PROJECT_PROMPT), Message("user", objective)]).text
    m = re.search(r"\{.*\}", reply, re.S)
    if not m:
        raise ProviderError(f"no JSON object in reply: {reply[:200]}")
    d = json.loads(m.group(0))
    from oresme.calc.materials import ALIASES
    material = ALIASES.get(d.get("material", "PLA"), d.get("material", "PLA"))
    if material not in MATERIALS:
        raise ProviderError(f"unknown material {material!r}")
    lcs = [LoadCase(c["id"], c.get("fixed", []), c.get("loads", []), c.get("description", ""), c.get("part"))
           for c in d.get("load_cases", [])]
    lc_ids = {c.id for c in lcs}
    mcs = [modal_case_from_dict(c) for c in d.get("modal_cases", []) or []]
    tcs = [thermal_case_from_dict(c) for c in d.get("thermal_cases", []) or []]
    bcs = [b for b in d.get("buckling_cases", []) or [] if b in lc_ids]
    acs = [actuator_case_from_dict(c) for c in d.get("actuator_cases", []) or [] if c.get("load")]
    macs = [machine_case_from_dict(c) for c in d.get("machine_cases", []) or [] if c.get("id") and c.get("kind") in _MACHINE_KINDS and c.get("loads")]
    pcs = [pose_case_from_dict(c) for c in d.get("pose_cases", []) or []]
    mocs = [motion_case_from_dict(c) for c in d.get("motion_cases", []) or [] if c.get("id")]
    fcs = [frame_case_from_dict(c) for c in d.get("frame_cases", []) or [] if c.get("id") and (c.get("supports") or c.get("loads"))]
    spec_ids = {"frame": {c.id for c in fcs}, "motion": {c.id for c in mocs}, "modal": {c.id for c in mcs}, "thermal": {c.id for c in tcs}, "buckling": set(bcs), "actuator": {c.id for c in acs}, "machine": {c.id for c in macs}, "pose": {c.id for c in pcs}}
    feats, manual = [], []
    for t in d.get("manual_checks", []) or []:
        manual.append({"text": t.get("text", "") if isinstance(t, dict) else str(t), "reason": "stated by the spec step as not measurable"})
    for f in d.get("features", []) or []:
        if _feature_ok(f):
            feats.append({"id": str(f["id"]), "x": float(f["x"]), "y": float(f["y"]), "d": float(f["d"]),
                          "tol": float(f.get("tol", 0.3)), "axis": f.get("axis", "z")})
        elif repair:
            manual.append({"text": f"feature {f!r}", "reason": "malformed feature definition"})
        else:
            raise ProviderError(f"malformed feature {f!r}")
    fids = {f["id"] for f in feats}
    reqs = []
    for r in d["requirements"]:
        base, _, lc = r["metric"].partition("@")
        problem = None
        if base.startswith("feature_") and base[8:] in fids and not lc:
            unit = ""
        elif base not in METRICS:
            problem, unit = f"model used unsupported metric {r['metric']!r}", ""
        elif base in PER_PAIR and "|" not in lc:
            problem, unit = f"metric {r['metric']!r} must be written {base}@A|B using the solids' labels", ""
        elif case_ids_ok(base, lc, lc_ids, spec_ids) is False:
            problem, unit = f"metric {r['metric']!r} needs a defined modal/buckling/thermal case (have {spec_ids})", ""
        elif base in PER_LOAD_CASE and lc not in lc_ids:
            problem, unit = f"metric {r['metric']!r} needs a defined load case (have {sorted(lc_ids)})", ""
        else:
            unit = METRICS[base]
        if problem:
            if not repair:
                raise ProviderError(problem)
            manual.append({"text": r.get("text") or r["metric"],
                           "reason": f"no tool measures {r['metric']!r}" if base not in METRICS else "needs a load case that was not defined"})
            continue
        reqs.append(Requirement(r["id"], r["text"], r["metric"], r["comparator"], float(r["target"]),
                                unit, float(r.get("tolerance", 0))))
    spec = ProjectSpec(objective, material, reqs, lcs, d.get("frame_note", ""), features=feats, manual_checks=manual,
                       modal_cases=mcs, thermal_cases=tcs, buckling_cases=bcs, supports_allowed=bool(d.get("supports_allowed", True)),
                       fits=list(d.get("fits") or []), stacks=list(d.get("stacks") or []), actuator_cases=acs, machine_cases=macs, pose_cases=pcs, motion_cases=mocs, frame_cases=fcs, **_mfg_fields(d))
    _apply_materials(spec, d)
    return spec


def _mfg_fields(d: dict) -> dict:
    """Harness-owned manufacturing fields; unknown process names and non-positive numbers fall back to the safe default (unset)."""
    pos = lambda k: (float(d[k]) if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool) and d[k] > 0 else None)
    p = str(d.get("process") or "").strip().lower().replace(" ", "_").replace("-", "_")
    return dict(process=p if p in ("cnc", "sheet_metal", "injection_mold", "cast") else "", cutter_dia_mm=pos("cutter_dia_mm"), draft_deg=pos("draft_deg"),
                sheet_thickness_mm=pos("sheet_thickness_mm"), k_factor=pos("k_factor"))


_MANUAL_WORDS = ("food safe", "food-safe", "food contact", "biocompatible", "skin contact", "medical", "potable")


def _apply_materials(spec: ProjectSpec, d: dict, repair: bool = True) -> None:
    """Parse the per-part material mapping / agent choice / service temperature; check names; food-safe words always become manual checks."""
    from oresme.calc.materials import ALIASES
    ok = lambda m: m in MATERIALS or ALIASES.get(m) in MATERIALS
    for k, v in list((d.get("materials") or {}).items()) + [(k, c) for k, cs in (d.get("agent_chooses_material") or {}).items() for c in cs]:
        if not ok(v):
            spec.manual_checks.append({"text": f"material {v!r} for {k!r} is not in the library", "reason": "unknown material ignored; choose from the library"})
    spec.materials = {str(k): ALIASES.get(v, v) for k, v in (d.get("materials") or {}).items() if ok(v)}
    spec.agent_chooses_material = {str(k): [ALIASES.get(c, c) for c in v if ok(c)] for k, v in (d.get("agent_chooses_material") or {}).items()}
    spec.agent_chooses_material = {k: v for k, v in spec.agent_chooses_material.items() if len(v) >= 1}
    if d.get("service_temp_c") is not None:
        spec.service_temp_c = float(d["service_temp_c"])
    spec.material = ALIASES.get(spec.material, spec.material)
    low = (spec.objective or "").lower()
    if any(w in low for w in _MANUAL_WORDS) and not any(any(w in (m.get("text", "").lower()) for w in _MANUAL_WORDS) for m in spec.manual_checks):
        spec.manual_checks.append({"text": "food safe / biocompatible use is claimed by the objective: material grade, additives, surface finish and (for prints) layer-line cleanability",
                                   "reason": "no software verifies food safety or biocompatibility; needs supplier certification / regulatory review"})


def spec_from_dict(d: dict) -> ProjectSpec:
    spec = _spec_from_dict_base(d)
    _apply_materials(spec, d)
    return spec


def _spec_from_dict_base(d: dict) -> ProjectSpec:
    """Deterministic spec (lab tasks are authored, not model-generated, so every builder gets the identical spec)."""
    reqs = [Requirement(r["id"], r["text"], r["metric"], r["comparator"], float(r["target"]),
                        METRICS.get(r["metric"].partition("@")[0], ""), float(r.get("tolerance", 0)))
            for r in d["requirements"]]
    lcs = [LoadCase(c["id"], c.get("fixed", []), c.get("loads", []), c.get("description", ""), c.get("part")) for c in d.get("load_cases", [])]
    return ProjectSpec(d["objective"], d.get("material", "PLA"), reqs, lcs, d.get("frame_note", ""), d.get("discipline", "mechanical"), d.get("motion"), d.get("features", []), d.get("sim"), float(d.get("fea_mesh_size", 3.0)), fixtures=d.get("fixtures", []),
                       modal_cases=[modal_case_from_dict(c) for c in d.get("modal_cases", [])],
                       thermal_cases=[thermal_case_from_dict(c) for c in d.get("thermal_cases", [])],
                       buckling_cases=list(d.get("buckling_cases", [])), supports_allowed=bool(d.get("supports_allowed", True)),
                       fits=list(d.get("fits") or []), stacks=list(d.get("stacks") or []),
                       actuator_cases=[actuator_case_from_dict(c) for c in d.get("actuator_cases", [])],
                       machine_cases=[machine_case_from_dict(c) for c in d.get("machine_cases", [])],
                       pose_cases=[pose_case_from_dict(c) for c in d.get("pose_cases", [])],
                       motion_cases=[motion_case_from_dict(c) for c in d.get("motion_cases", [])],
                       frame_cases=[frame_case_from_dict(c) for c in d.get("frame_cases", [])], probes=[dict(c) for c in d.get("probes", []) or []], playbook=dict(d.get("playbook") or {}), **_mfg_fields(d))
