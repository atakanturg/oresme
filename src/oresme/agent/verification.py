"""Run the spec's existing checks without asking a model to schedule each one.

This is orchestration only: the same tools write the ledger, and finish remains
the only delivery gate. Errors never become a passing measurement.
"""
from __future__ import annotations


def verify(box) -> str:
    spec = box.st.spec
    calls = []
    if spec.discipline == "electronics":
        calls = [("erc", {}), ("simulate", {})]
        sim = spec.sim or {}
        if sim.get("tolerances"):
            calls.append(("worst_case", {}))
        metrics = {r.metric for r in spec.requirements}
        if any(m.startswith("mc:") for m in metrics):
            calls.append(("monte_carlo", {}))
        if any(m.startswith("temp:") for m in metrics):
            calls.append(("temp_sweep", {}))
        if metrics & {"drc_violations", "unconnected_items", "board_area_mm2", "track_length_mm", "via_count", "decap_max_mm", "decap_far_count", "connector_edge_mm", "longest_net_mm", "trace_width_short_count", "pcb:min_power_trace_margin", "pcb:footprint_value_bad", "pcb:silk_ref_missing", "pcb:hotloop_max_mm"}:
            calls.append(("layout", {}))
    else:
        calls = [("build", {})]
        for tool, field, arg in [
            ("fea", "load_cases", "load_case"),
            ("modal", "modal_cases", "case"),
            ("thermal", "thermal_cases", "case"),
            ("mechanism_check", "motion_cases", "case"),
            ("robot_check", "pose_cases", "case"),
            ("frame_check", "frame_cases", "case"),
            ("size_motor", "actuator_cases", "case"),
        ]:
            calls.extend((tool, {arg: c.id}) for c in getattr(spec, field, []) or [])
        calls.extend(("buckle", {"case": bid}) for bid in spec.buckling_cases)
        if spec.fits:
            calls.append(("fit", {}))
        if spec.stacks:
            calls.append(("stackup", {}))
        if any(r.metric in {"print_time_min", "filament_g", "layer_count"} for r in spec.requirements):
            calls.append(("slice", {}))
    lines = []
    for name, args in calls:
        result = box.call(name, args)
        lines.append(f"{name}: {result[:240]}")
        if name == "build" and box.st.built_hash != box.st.design_hash():
            break   # do not analyze the previous geometry after a failed build
    report = box._report()
    failures = [f for f in report.findings if f.status != "pass"]
    lines.append(f"{len(report.findings) - len(failures)}/{len(report.findings)} checks pass on current design.")
    for f in failures:
        r = f.requirement
        value = f.measurement.value if f.measurement else "unmeasured"
        lines.append(f"{r.id}: {r.metric} {r.comparator} {r.target:g}: {value} [{f.status}]")
    lines.append("Call finish only after required checks pass. Verification does not deliver the design.")
    return "\n".join(lines)
