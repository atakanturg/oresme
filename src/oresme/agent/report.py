from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from oresme.harness.requirements import Evidence
from oresme.harness.rules import active_requirements, advisories
from oresme.harness.validation import validate

_FILES = {
    "design.py": "editable parametric source",
    "design.json": "editable circuit source",
    "params.json": "",
    "design.step": "",
    "design.kicad_sch": "",
    "design.kicad_pcb": "",
    "materials.json": "",
    "parts.json": "",
    "mech.json": "",
    "bom.json": "",
    "BOM.csv": "",
    "frame.json": "",
    "cut_list.csv": "",
    "frame_error.txt": "frame export error",
    "robot.json": "",
    "renders/board_top_3d.png": "",
    "renders/board_iso_3d.png": "",
    "renders/board_2d.svg": "",
    "TEST_PLAN.md": "bench and physical test plan generated from the ledger",
    "TEST_PLAN_error.txt": "test plan generation error",
}


def write_delivery(st, steps: int) -> Path:
    """Write the artifacts and an honest report. Delivery status reflects only current-design measurements."""
    out = st.project / "deliverable"
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=st.project, prefix=".delivery-") as temp:
        stage = Path(temp)
        design_hash = st.design_hash()
        _write_artifacts(st, stage, design_hash)
        delivered = _write_report(st, stage, design_hash, steps)
        for name in (*_FILES, "REPORT.md"):
            source, target = stage / name, out / name
            if source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)
            elif target.is_file():
                target.unlink()
    st.delivered = delivered
    return out / "REPORT.md"


def _write_artifacts(st, out: Path, design_hash: str) -> None:
    elec = st.spec.discipline == "electronics"
    if st.script:
        (out / ("design.json" if elec else "design.py")).write_text(st.script)
    (out / "params.json").write_text(json.dumps(st.params, indent=2))
    if not elec and getattr(st, "frame", None):
        from oresme.tools import frames as fm
        (out / "frame.json").write_text(json.dumps(st.frame, indent=2))
        try:
            script = st.script or fm.frame_script(st.frame)
            if not st.script:
                (out / "design.py").write_text(script)
            fm.write_cut_list(st.frame, out / "cut_list.csv", st.spec.materials)
            if st.step is None or st.built_hash != design_hash or not st.step.is_file():
                from oresme.tools.cad import run_cad_script
                r = run_cad_script(script, st.project / f"build_final_{design_hash}", st.material.density_g_cm3,
                                   params=st.params, motion=st.spec.motion, fixtures=st.spec.fixtures,
                                   part_density={**fm.part_densities(st.frame, st.spec.materials), **st.part_density()},
                                   part_color=st.part_color())
                st.step, st.built_hash = r.step_path, design_hash
        except Exception as e:
            (out / "frame_error.txt").write_text(f"{type(e).__name__}: {e}")
    if getattr(st, "robot", None):
        (out / "robot.json").write_text(json.dumps(st.robot, indent=2))
    if st.step and st.built_hash == design_hash and st.step.is_file():
        (out / ("design.kicad_sch" if elec else "design.step")).write_bytes(st.step.read_bytes())
        if not elec:     # per-part materials sidecars: used by the multi-material 3MF/AMF export and the STEP colours
            (out / "materials.json").write_text(json.dumps({"default": st.material.name, "parts": {k: st.material_for(k).name for k in [*st.spec.materials, *st.part_materials]}}, indent=2))
            for name in ("parts.json", "mech.json", "bom.json", "frame.json"):
                sidecar = st.step.with_name(name)
                if sidecar.is_file() and not (out / name).is_file():
                    (out / name).write_bytes(sidecar.read_bytes())
            if (out / "frame.json").is_file() and not getattr(st, "frame", None):     # frame embedded in the CAD script
                from oresme.tools import frames as fm
                try:
                    fm.write_cut_list(json.loads((out / "frame.json").read_text()), out / "cut_list.csv", st.spec.materials)
                except Exception as e:
                    (out / "frame_error.txt").write_text(f"{type(e).__name__}: {e}")
            if (out / "bom.json").is_file():
                from oresme.tools.assembly import write_bom
                write_bom(json.loads((out / "bom.json").read_text()), out / "BOM.csv")
    if elec and st.pcb and st.pcb_hash == design_hash and st.pcb.is_file():
        (out / "design.kicad_pcb").write_bytes(st.pcb.read_bytes())
        renders = out / "renders"
        try:        # renders/ : 3-D top + iso with components, and a clean 2-D SVG without zone fill
            from oresme.tools.pcbrender import render_board
            rendered = render_board(out / "design.kicad_pcb", renders)
        except Exception:
            rendered = {}
        for path in renders.iterdir() if renders.is_dir() else ():
            if path.is_file() and not isinstance(rendered.get(path.name), str):
                path.unlink()


def _write_report(st, out: Path, design_hash: str, steps: int) -> bool:
    elec = st.spec.discipline == "electronics"
    ms = st.current_measurements()
    have = {m.metric for m in ms}
    has_simulation = any(m.evidence == Evidence.SIMULATED for m in ms)
    reqs = active_requirements(st.spec, have)
    ff = False
    if elec:        # circ1: the free-form gates (claim integrity, class checklist, hand cross-check) must show in the report exactly as they were decided
        from oresme.agent.freeform import extras, is_freeform
        ff = is_freeform(st)
        if ff:
            r2, m2 = extras(st)
            reqs, ms = reqs + r2, ms + m2
    if getattr(st.spec, "playbook", None):
        from oresme.harness import playbook as _pb
        reqs, ms = _pb.extras(st, reqs, ms)
    rep = validate(reqs, ms)
    adv = advisories(st.spec, ms, st.materials_used() if hasattr(st, 'materials_used') else None)
    expected_files = []
    if elec:
        expected_files.append("design.kicad_sch")
        if any(r.id.startswith("E-PCB-") for r in reqs):
            expected_files.append("design.kicad_pcb")
    elif st.script or st.frame or st.step:
        expected_files.append("design.step")
    missing_files = [name for name in expected_files if not (out / name).is_file()]
    delivered = st.delivered and st.delivered_hash == design_hash and rep.all_pass and not missing_files
    if delivered:
        status = "VERIFIED against the stated requirements"
    elif rep.failures():
        status = "NOT VERIFIED (requirements failed or lack qualifying evidence)"
    elif missing_files:
        status = "NOT VERIFIED (current design files are missing)"
    elif rep.findings:
        status = "NOT VERIFIED (delivery gate did not pass)"
    else:
        status = "NOT VERIFIED (no automated requirements)"
    lines = ["# Oresme delivery report\n", f"**Status: {status}**  (design {design_hash}, {steps} agent steps)\n",
             f"Objective: {st.spec.objective}\n", *([] if elec else [f"Material: {st.material.name} — {st.material.note or 'typical handbook values'}\n"]),
             "## Requirements and hard process rules\n", "```", rep.render(), "```\n",
             "## Advisories (non-blocking)\n", *([f"- {a}" for a in adv] or ["- none"]), "\n## Assumptions and limits\n",
             "- Nothing here has been physically tested."]
    if elec:
        if has_simulation:
            lines.append("- Circuit simulations depend on the device models and tolerances configured in the bench.")
        if "erc_errors" in have:
            lines.append("- KiCad ERC covers connectivity and pin-type rules.")
        if (out / "design.kicad_pcb").is_file() and {"drc_violations", "unconnected_items"} <= have:
            lines.append("- KiCad DRC checked the current PCB against its configured rules.")
        elif not (out / "design.kicad_pcb").is_file():
            lines.append("- No current PCB file is available.")
    else:
        lines.append("- Material properties are typical handbook values. Real parts vary by grade, process and orientation.")
        if any(metric.startswith("fea_deflection_change_pct@") for metric in have):
            lines.append("- Static FEA uses linear-elastic material and ideal supports. Peak stress near supports and corners depends on mesh size.")
        if "min_wall_thickness_mm" in have:
            lines.append("- Minimum wall thickness is an approximate ray-sampling bound.")
    if ff and any(r.id.startswith("CLAIM-") for r in st.spec.requirements):
        d = json.loads(st.script) if st.script else {}
        lines += ["- BEHAVIOUR CLAIMS ARE AGENT-AUTHORED: the user's request had no harness-owned test fixture, so the simulation bench "
                  "(sources, analysis, probes) and the CLAIM-n requirements above were written by the design agent. Audit them before relying on them.",
                  f"- Bench analysis: {d.get('analysis')}; probes: {d.get('probes')}"]
    lines += _mechanical_limits(st, have) if not elec else []
    if ff:
        from oresme.agent.freeform import current_xchecks
        xs = current_xchecks(st)
        lines += ["\n## Hand-calculation cross-check (proof artifact)\n"]
        if xs:
            lines += ["| check | hand calculation | calculated | simulated metric | simulated | difference | tolerance |", "|---|---|---|---|---|---|---|"]
            lines += [f"| {x['name']} | `{x['expr']}` | {x['calc']:.5g} | {x['metric']} | {x['sim']:.5g} | {x['err_pct']:.2f} % | {x['tol']:g} % ({'ok' if x['ok'] else 'EXCEEDED'}) |" for x in xs]
            lines += ["", "Agreement of two models written in the same session shows the netlist does what the arithmetic says; it does not show the arithmetic or the model matches real parts."]
        else:
            lines += ["- none recorded (the circuit class did not require it or the agent did not call xcheck)."]
        from oresme.tools.circ_checklist import run as chk_run
        try:
            ck = chk_run(json.loads(st.script)["circuit"], st.spec.objective)
            if ck["classes"]:
                lines += ["\n## Object-class checklist (structural presence only)\n", f"Classes: {', '.join(ck['classes'])}; {ck['checked']} items checked, {ck['skipped']} not applicable, {len(ck['missing'])} missing."]
                lines += [f"- MISSING {c}: {t}" for c, i, t in ck["missing"]]
        except Exception:
            pass
    if getattr(st.spec, "playbook", None):
        from oresme.harness import playbook as _pb
        lines += _pb.render_artifacts(st)
    lines += ["\n## Open items\n"]
    lines += [f"- Rebuild the current design to regenerate {name}." for name in missing_files]
    for finding in rep.failures():
        r, m = finding.requirement, finding.measurement
        if finding.status == "fail":
            lines.append(f"- Revise and recheck {r.id} ({r.text}). The measured value was {m.value:g}{r.unit}.")
        elif m is None:
            lines.append(f"- Run the check for {r.id} ({r.text}) to obtain a current measurement.")
        elif m.evidence == Evidence.NEEDS_CERTIFICATION:
            lines.append(f"- Obtain certification evidence for {r.id} ({r.text}).")
        elif m.evidence == Evidence.NEEDS_PHYSICAL_TEST:
            lines.append(f"- Obtain a physical test result for {r.id} ({r.text}).")
        else:
            lines.append(f"- Resolve {r.id} ({r.text}) with qualifying evidence. Current evidence is marked {m.evidence.value}.")
    lines += [f"- Manual check — {m['text']} ({m['reason']})." for m in st.spec.manual_checks]
    if rep.all_pass and not delivered:
        lines.append("- Review the delivery gate before treating the design as verified.")
    try:
        from oresme.harness.testplan import render
        (out / "TEST_PLAN.md").write_text(render(reqs, ms, st.spec.manual_checks, st.spec.objective, design_hash))
        lines.append("- See TEST_PLAN.md for physical confirmation methods and pass criteria.")
    except Exception as e:
        (out / "TEST_PLAN_error.txt").write_text(f"{type(e).__name__}: {e}")
    lines += ["\n## Files\n"]
    lines += [f"- deliverable/{name}" + (f" ({description})" if description else "")
              for name, description in _FILES.items() if (out / name).is_file()]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")
    return delivered


def _mechanical_limits(st, have: set[str]) -> list[str]:
    lines = []
    sp = st.spec
    if st.has_part_materials():
        lines.append("- Materials by part — " + ", ".join(
            f"{k}={st.material_for(k).name}" for k in sorted({**sp.materials, **st.part_materials})) + f". Default material is {st.material.name}.")
    if any(metric.startswith("safety_factor_printed@") for metric in have) and (
            st.material.anisotropic or any(st.material_for(k).anisotropic for k in [*sp.materials, *st.part_materials])):
        lines.append("- Printed strength estimates assume typical strength reduction across layers. Check with a printed test coupon.")
    for m in sp.manual_checks:
        if any(w in m.get("text", "").lower() for w in ("food", "biocompat", "medical")):
            lines.append("- NOT VERIFIED BY SOFTWARE: food-safe / biocompatible use needs supplier certification and regulatory review.")
            break
    case_limits = {
        "fea_deflection_change_pct": "Static load cases defined by the spec",
        "modal_change_pct": "Modal analysis assumes rigid supports, undamped motion and the mass of the modelled solid",
        "buckling_change_pct": "Linear buckling analysis assumes ideal supports and perfect geometry",
        "thermal_change_pct": "Steady-state thermal analysis assumes constant conductivity and convection coefficients",
        "motor_torque_margin": "Motor sizing uses catalogue and typical values. Confirm ratings against the selected motor datasheet",
        "joint_torque_nm": "Robot statics assume rigid links",
        "tip_deflection_mm": "MuJoCo hold simulations use rigid links and harness-fixed servo stiffness",
        "motion_max_interference_mm3": "Mechanism sweeps use rigid bodies and measure interference as geometric overlap at sampled poses",
    }
    for metric, limit in case_limits.items():
        cases = sorted(key.split("@", 1)[1] for key in have if key.startswith(f"{metric}@"))
        if cases:
            lines.append(f"- {limit} ({', '.join(cases)}).")
    return lines
