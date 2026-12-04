"""Blind build + same-code scoring. Layout:
  lab/tasks/<id>/task.json      authored spec (functional envelope + targets), NEVER the reference geometry
  lab/references/<ref>/...      professional files; builders never receive these paths
  lab/runs/registry.jsonl       hash-chained records of every build and score
  lab/runs/<run_id>/            builder workdir (own project dir; no reference material)
"""
from __future__ import annotations

import json
import time

try:    # must load before OpenCASCADE (build123d/OCP): gmsh's bundled OCC segfaults in the bonded multi-part mesh if OCP was loaded first
    import gmsh  # noqa: F401
except ImportError:
    pass
from dataclasses import dataclass
from pathlib import Path

from oresme.agent.analysis import fea_measurements
from oresme.agent.runner import run_agent
from oresme.calc.materials import get_material
from oresme.harness.rules import advisories, gate_requirements
from oresme.harness.spec import ProjectSpec, spec_from_dict
from oresme.harness.validation import Measurement, validate
from oresme.providers.base import Provider

from .contamination import audit, reference_tokens, sha256_file, sha256_tree
from .registry import Registry
from .scorecard import Scorecard, compare, measure_mesh_file, measure_step_file, scorecard

LAB = Path(__file__).resolve().parents[3] / "lab"
SRC = Path(__file__).resolve().parents[1]


@dataclass
class Task:
    id: str
    raw: dict
    spec: ProjectSpec
    path: Path

    @property
    def sha(self) -> str:
        return sha256_file(self.path)


def load_task(task_id: str, lab: Path = LAB) -> Task:
    p = lab / "tasks" / task_id / "task.json"
    raw = json.loads(p.read_text())
    for fx in raw["spec"].get("fixtures", []):         # fixture STEP paths are relative to the task folder
        fx["step"] = str((p.parent / fx["step"]).resolve())
    return Task(raw["id"], raw, spec_from_dict(raw["spec"]), p)


def _tokens(task: Task, lab: Path) -> list[str]:
    ref = task.raw.get("reference") or {}
    files = [Path(f).name for f in ref.get("files", [])]
    hashes = [sha256_file(lab / "references" / f) for f in ref.get("files", []) if (lab / "references" / f).is_file()]
    return reference_tokens(ref.get("id", ""), ref.get("name", ""), ref.get("urls", []), hashes, files)


def blind_build(task: Task, provider: Provider, label: str, lab: Path = LAB, max_steps: int = 30,
                on_event=lambda s: None) -> dict:
    reg = Registry(lab / "runs" / "registry.jsonl")
    toks = _tokens(task, lab)
    pre = audit({"brief": task.spec.objective + task.spec.frame_note + json.dumps(task.raw["spec"])}, toks)
    if pre:
        raise RuntimeError(f"task spec leaks reference identifiers: {[(t.token, t.where) for t in pre]}")
    run_id = f"{task.id}-{label}-{int(time.time())}"
    project = lab / "runs" / run_id
    if project.exists():
        raise FileExistsError(f"run folder {run_id} exists; pick a different --label (a shared folder would mix two runs)")
    res = run_agent(task.spec, provider, project, max_steps, on_event)
    activity = "\n".join(getattr(provider, "activity", []))
    seen = {"provider_commands": activity, "history": (project / ".oresme" / "history.jsonl").read_text() if (project / ".oresme" / "history.jsonl").exists() else "",
            "script": res.state.script}
    taints = audit(seen, toks)
    step = project / "deliverable" / ("design.json" if task.spec.discipline == "electronics" else "design.step")
    return reg.append("build", run_id=run_id, task=task.id, task_sha=task.sha, harness_sha=sha256_tree(SRC),
                      provider=getattr(provider, "name", "?"), model=getattr(provider, "model", None),
                      isolated=bool(getattr(provider, "isolated", False)), provider_commands=len(getattr(provider, "activity", [])), label=label, delivered=res.delivered,
                      steps=res.steps, design_hash=res.state.design_hash(), params=res.state.params,
                      step_sha=sha256_file(step) if step.exists() else None,
                      contamination=[t.__dict__ for t in taints], contaminated=bool(taints))


def measure_circuit(script_json: str, spec: ProjectSpec, workdir: Path) -> list[Measurement]:
    """Identical code path to the design agent's own erc + simulate tools."""
    from oresme.agent.etools import ElecBox
    from oresme.agent.state import DesignState
    from oresme.harness.history import ProjectHistory
    st = DesignState(spec, get_material(spec.material), Path(workdir))
    st.script = script_json
    box = ElecBox(st, ProjectHistory(Path(workdir)))
    box.t_erc()
    box.t_simulate()
    if (spec.sim or {}).get("tolerances"):
        box.t_worst_case()
    if any(r.metric in {"drc_violations", "unconnected_items", "trace_width_short_count", "pcb:min_power_trace_margin", "pcb:footprint_value_bad", "pcb:silk_ref_missing", "pcb:hotloop_max_mm"} for r in spec.requirements):
        box.t_layout()
    return st.current_measurements()


def measure_all(step: Path, spec: ProjectSpec, workdir: Path) -> list[Measurement]:
    """Identical measurement code for built parts and professional references."""
    if spec.discipline == "electronics":
        return measure_circuit(Path(step).read_text(), spec, workdir)
    mat = get_material(spec.material)
    pd = {k: get_material(v).density_g_cm3 for k, v in (getattr(spec, "materials", None) or {}).items()}     # harness-owned per-part materials
    ms = (measure_mesh_file(step, mat.density_g_cm3, spec.features) if Path(step).suffix.lower() == ".stl"
          else measure_step_file(step, mat.density_g_cm3, workdir, spec.features, spec.motion, spec.fixtures, probes=getattr(spec, "probes", None), **({"part_density": pd} if pd else {})))
    parts = pm = None
    needs_part_metadata = bool(pd) or any(lc.part for lc in spec.load_cases)
    if needs_part_metadata and Path(step).suffix.lower() != ".stl":
        # Use the sidecar paired with the actual input STEP. measure_step_file re-imports
        # geometry into workdir/design.step and can normalize/loss labels; that copy is
        # suitable for geometry metrics but not for selected-part identity.
        from oresme.tools.fea import load_parts
        parts = load_parts(Path(step))
        pm = ({p["label"]: get_material(spec.materials.get(p["label"]) or spec.material) for p in parts}
              if parts and pd else None)
    for lc in spec.load_cases:
        fea, _notes, _n = fea_measurements(step, mat, lc, spec.fea_mesh_size, parts=parts, part_mats=pm)
        ms += list(fea.values()) and [Measurement(k, m.value, m.evidence, m.source) for k, m in fea.items()]
    from oresme.agent.analysis import buckling_measurements, modal_measurements, thermal_measurements
    for c in spec.modal_cases:
        ms += [Measurement(k, m.value, m.evidence, m.source) for k, m in modal_measurements(step, mat, c, spec.fea_mesh_size, parts=parts, part_mats=pm)[0].items()]
    for tc in spec.thermal_cases:
        ms += [Measurement(k, m.value, m.evidence, m.source) for k, m in thermal_measurements(step, mat, tc, spec.fea_mesh_size, parts=parts, part_mats=pm)[0].items()]
    lcs = {lc.id: lc for lc in spec.load_cases}
    for bid in spec.buckling_cases:
        ms += [Measurement(k, m.value, m.evidence, m.source) for k, m in buckling_measurements(step, mat, lcs[bid], spec.fea_mesh_size)[0].items()]
    from oresme.harness.rules import FDM_MATERIALS
    if mat.name in FDM_MATERIALS and Path(step).suffix.lower() != ".stl":    # same print analysis the agent's build runs (no slicer: sliced figures are not scored)
        from oresme.tools import print3d
        axes = [a for lc in spec.load_cases for a in print3d.load_axes_from_lc(lc)]
        try:      # multi-part assemblies with touching solids can defeat the mesh section code: print metrics are then simply not measured
            ms += list(print3d.full_analysis(step, None, spec.material, mat.density_g_cm3, load_axes=axes, slice_it=False,
                                             supports=spec.supports_allowed)["measurements"])
        except Exception:
            if not getattr(spec, "motion_cases", None):
                raise
    mj = Path(step).with_name("mech.json")
    if getattr(spec, "motion_cases", None) and mj.exists():     # same sweep code as the agent's mechanism_check (mech.json sits beside the deliverable STEP)
        from oresme.harness.requirements import Evidence
        from oresme.tools import mechanism as mc
        mech = json.loads(mj.read_text())
        for c in spec.motion_cases:
            try:
                ms += [Measurement(f"{k}@{c.id}", float(v), Evidence(ev), src) for k, v, ev, src in mc.run_isolated(step, mech, c.worker_dict(), {}, mat.density_g_cm3) if v == v]
            except mc.MechError:
                pass
    ms += _actuator_pose_measurements(step, spec, ms)
    ms += _frame_measurements(step, spec)
    return ms


def _frame_measurements(step: Path, spec: ProjectSpec) -> list[Measurement]:
    """Spec-owned frame cases on frame.json beside the deliverable STEP (same solver call as the agent's frame_check)."""
    fj = Path(step).with_name("frame.json")
    if not getattr(spec, "frame_cases", None) or not fj.exists():
        return []
    from oresme.harness.requirements import Evidence
    from oresme.tools import frames as fm
    frame = json.loads(fj.read_text())
    out = [Measurement(k, v, Evidence.CALCULATED, "frames.summary") for k, v in fm.summary(frame, spec.materials).items()]
    for c in spec.frame_cases:
        try:
            ms, _ = fm.frame_metrics(frame, fm.frame_case_dict(c), spec.materials)
        except fm.FrameError:
            continue
        out += [Measurement(f"{k}@{c.id}", v, Evidence.SIMULATED, "frames.analyze: 3-D beam elements on catalogue sections (assumed)") for k, v in ms.items()]
    return out


def _actuator_pose_measurements(step: Path, spec: ProjectSpec, ms: list[Measurement]) -> list[Measurement]:
    """Spec-owned actuator cases (size_motor: the lightest passing member of the case's motor family, ratio 1, unless sizing.json beside the STEP
    names {case: {motor, ratio}}) and pose cases (robot_check on robot.json beside the STEP; links whose name equals a labelled solid use the CAD mass
    of that solid as a slender rod of the declared length_mm, so an under-declared mass_g cannot pass)."""
    from oresme.harness.requirements import Evidence
    out: list[Measurement] = []
    step = Path(step)
    if getattr(spec, "actuator_cases", None):
        from oresme.tools import actuators as act
        sj = step.with_name("sizing.json")
        pick = json.loads(sj.read_text()) if sj.exists() else {}
        for c in spec.actuator_cases:
            fam = act.family_members(c.motor)
            if not fam:
                continue
            ch = pick.get(c.id) or {}
            ratio = float(ch.get("ratio", 1.0))
            if ch.get("motor") and any(m["id"].lower() == str(ch["motor"]).lower() for m in fam):
                m = next(m for m in fam if m["id"].lower() == str(ch["motor"]).lower())
                s = act.size_load_case(c.load, m["id"], ratio)
            else:
                m, s = sorted(((m, act.size_load_case(c.load, m["id"], ratio)) for m in fam),
                              key=lambda x: (not x[1].ok, x[0]["mass_kg"] if x[1].ok else -x[1].metrics["motor_torque_margin"]))[0]
            out += [Measurement(f"{k}@{c.id}", v, Evidence.CALCULATED, f"actuators.size_load_case ({m['id']}, ratio {ratio:g}; assumed_typical DB)") for k, v in s.metrics.items()]
    rj = step.with_name("robot.json")
    if getattr(spec, "pose_cases", None) and rj.exists():
        from oresme.tools import robot as rb
        r = json.loads(rj.read_text())
        have = {m.metric: m.value for m in ms}
        for l in r["links"]:
            cad = have.get(f"part_mass_g@{l['name']}")
            if cad is not None and l.get("length_mm") is not None:
                l.pop("solid", None); l.pop("step", None); l["mass_g"] = cad
            elif "solid" in l or "step" in l:
                l.setdefault("density_g_cm3", get_material(spec.material).density_g_cm3)
        for c in spec.pose_cases:
            try:
                res = rb.analyze_pose(r, {"id": c.id, "joints": c.joints, "payload_kg": c.payload_kg, "reach_mm": c.reach_mm,
                                          "torque_limit_nm": c.torque_limit_nm, "extra": c.extra, "kp_nm_rad": c.kp_nm_rad or rb.KP_DEFAULT}, step)
            except Exception:
                continue
            out += [Measurement(f"{k}@{c.id}", v, Evidence(ev), "robot.analyze_pose (rigid links)" + (" + MuJoCo" if ev == "simulated" else "")) for k, (v, ev) in res["metrics"].items()]
    return out


def score_subject(subject: str, step: Path, spec: ProjectSpec, workdir: Path) -> tuple[Scorecard, list[str]]:
    ms = measure_all(step, spec, workdir)
    have = {m.metric for m in ms}
    reqs = list(spec.requirements) + [r for r in gate_requirements(spec) if r.metric in have or "@" in r.metric]
    card = scorecard(subject, ms, reqs)
    return card, advisories(spec, ms)


def _score_built(subject: str, step: Path, spec: ProjectSpec, workdir: Path):
    """A builder's output that cannot be measured is a recorded FAILURE of the builder, never a crash of the lab."""
    try:
        return score_subject(subject, step, spec, workdir)
    except Exception as e:      # CircuitError, SpiceError, KicadError, CadError, FeaError, missing/invalid files
        card = Scorecard(subject, {}, {r.id: False for r in spec.requirements}, False, [f"UNSCORABLE: {type(e).__name__}: {str(e)[:300]}"])
        return card, []


def compare_run(task: Task, run_id: str, lab: Path = LAB) -> dict:
    if not task.raw.get("reference"):   # twins: builder-only scoring against the spec
        built, adv = _score_built(f"built:{run_id}", lab / "runs" / run_id / "deliverable" / f"design.{'json' if task.spec.discipline == 'electronics' else 'step'}", task.spec,
                                   lab / "runs" / run_id / "score" / "built")
        cmp = {"verdict": "builder-only (no reference)", "requirements": {k: {"built": v, "reference": None} for k, v in built.passes.items()},
               "metrics": {}}
        return Registry(lab / "runs" / "registry.jsonl").append("compare", run_id=run_id, task=task.id, built=built.__dict__,
                                                                reference=None, comparison=cmp, built_advisories=adv, reference_advisories=[])
    ref_files = task.raw["reference"]["files"]
    ref_step = lab / "references" / ref_files[0]
    ext = "json" if task.spec.discipline == "electronics" else "step"
    built_step = lab / "runs" / run_id / "deliverable" / f"design.{ext}"
    out = lab / "runs" / run_id / "score"
    built, b_adv = _score_built(f"built:{run_id}", built_step, task.spec, out / "built")
    ref, r_adv = score_subject(f"reference:{task.raw['reference']['id']}", ref_step, task.spec, out / "ref")
    cmp = compare(built, ref)
    rec = Registry(lab / "runs" / "registry.jsonl").append(
        "compare", run_id=run_id, task=task.id, ref_sha=sha256_file(ref_step), built=built.__dict__, reference=ref.__dict__,
        comparison=cmp, built_advisories=b_adv, reference_advisories=r_adv)
    return rec


RAW_ELEC = """You design ONE circuit. Reply with ONLY a JSON object {"circuit": {"parts":[{"ref","lib","value"}], "nets":{"NET":["R1.1",...]},
"power_flags":[...]}} using pin NUMBERS. Libs: Device:R/C/L (pins 1,2), Device:LED/D (1=K,2=A), Simulation_SPICE:OPAMP (1=+in,2=-in,3=V+,4=V-,5=out).
A fixed test fixture supplies all sources/supplies on the interface nets; do NOT add sources. Net GND is ground."""
RAW_MECH = """You write build123d (Python) for ONE physical part: `from build123d import *`, millimetres, final Shape in `result`, no I/O.
Reply with a single ```python block only."""


def raw_build(task: Task, provider: Provider, label: str, lab: Path = LAB) -> dict:
    """One-shot baseline for the SAME model: the same spec text, no tools, no feedback, no iteration. Scored identically."""
    import re
    from oresme.agent.runner import describe
    from oresme.providers.base import Message
    from oresme.tools.cad import run_cad_script
    reg = Registry(lab / "runs" / "registry.jsonl")
    toks = _tokens(task, lab)
    if audit({"brief": json.dumps(task.raw["spec"])}, toks):
        raise RuntimeError("task spec leaks reference identifiers")
    run_id = f"{task.id}-raw-{label}-{int(time.time())}"
    if (lab / "runs" / run_id).exists():
        raise FileExistsError(f"run folder {run_id} exists; pick a different --label")
    out = lab / "runs" / run_id / "deliverable"
    out.mkdir(parents=True, exist_ok=True)
    elec = task.spec.discipline == "electronics"
    text = provider.complete([Message("system", RAW_ELEC if elec else RAW_MECH), Message("user", describe(task.spec))]).text
    ok = False
    (out / "RAW_RESPONSE.txt").write_text(text)      # keep the model's verbatim answer so any failure can be audited
    try:
        if elec:
            m = re.search(r"\{.*\}", text, re.S)
            d = json.loads(m.group(0))
            (out / "design.json").write_text(json.dumps({"circuit": d.get("circuit", d), "analysis": [], "probes": {}}, sort_keys=True))
            ok = True
        else:
            m = re.search(r"```(?:python)?\n(.*?)```", text, re.S)
            res = run_cad_script(m.group(1) if m else text, out / "cad", task.spec and get_material(task.spec.material).density_g_cm3,
                                   fixtures=task.spec.fixtures)
            (out / "design.step").write_bytes(res.step_path.read_bytes())
            ok = True
    except Exception as e:
        (out / "ERROR.txt").write_text(str(e))
    taints = audit({"output": text, "commands": "\n".join(getattr(provider, "activity", []))}, toks)
    return reg.append("build", run_id=run_id, task=task.id, task_sha=task.sha, harness_sha=sha256_tree(SRC), harness=False, mode="raw-one-shot",
                      provider=getattr(provider, "name", "?"), model=getattr(provider, "model", None),
                      isolated=bool(getattr(provider, "isolated", False)), label=label, delivered=ok, steps=1, design_hash=None,
                      params={}, step_sha=None, contamination=[t.__dict__ for t in taints], contaminated=bool(taints))
