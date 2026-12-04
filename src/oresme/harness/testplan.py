"""TEST_PLAN.md: deterministic bench/physical test plan generated from the requirement list + the measurement ledger.

Rule: every requirement appears exactly once; every ledger entry whose evidence is assumed / needs_physical_test / needs_certification
and every spec manual check ALSO appears exactly once. Pass criteria are copied from the spec (comparator, target, unit, tolerance).
Method and equipment come from a FIXED keyword table in this file (a generic starting point, not from the spec, not vendor advice).
Nothing here is a measurement and no test was run."""
from __future__ import annotations

from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement, validate

BENCH_EVIDENCE = (Evidence.ASSUMED, Evidence.NEEDS_PHYSICAL_TEST, Evidence.NEEDS_CERTIFICATION)

# (substring of metric id, method, equipment). First match wins; order matters.
_TABLE = [
    ("@rate", "Measure operating voltage/current/temperature of the stressed part at worst-case load and ambient; compare with the datasheet rating.",
     ["DMM", "oscilloscope + current probe", "thermocouple or IR camera", "programmable load / supply"]),
    ("efficiency", "Measure input and output power at the stated load with time-averaged readings.", ["power analyzer or 2 DMMs", "electronic load", "bench supply"]),
    ("ripple", "Measure output ripple at the load pins, 20 MHz bandwidth limit, short ground spring.", ["oscilloscope", "ground-spring probe tip", "electronic load"]),
    ("pwr:", "Measure the stated supply figure at the stated input/load.", ["bench supply", "electronic load", "oscilloscope", "DMM"]),
    ("stab:", "Inject a small signal in the loop (or step the load) and read phase margin / ringing.", ["network analyzer or oscilloscope + signal generator", "injection resistor"]),
    ("ac:", "Sweep a sine input and read the output amplitude/-3 dB point.", ["signal generator", "oscilloscope", "DMM"]),
    ("thd", "Drive a low-distortion sine and read harmonics.", ["low-distortion generator", "audio analyzer or oscilloscope with FFT"]),
    ("noise", "Measure output noise with the input terminated, bandwidth stated.", ["oscilloscope or noise meter", "shielded termination"]),
    ("temp", "Soak at the stated temperatures and re-measure.", ["thermal chamber", "thermocouple", "DMM"]),
    ("drc", "Visual and electrical inspection of the first board; continuity checks.", ["DMM", "magnifier or microscope"]),
    ("mass", "Weigh the finished part.", ["scale (0.1 g or better)"]),
    ("com_", "Locate the centre of mass by balancing/suspension.", ["scale", "knife-edge or plumb line"]),
    ("safety_factor", "Load the part to the specified load (proof test) and inspect; then to failure on spare samples if allowed.", ["test rig or dead weights", "load cell", "dial indicator"]),
    ("stress", "Load test with strain gauges or deflection proxy.", ["test rig", "strain gauges + DAQ or dial indicator"]),
    ("deflection", "Apply the load and measure displacement.", ["test rig or dead weights", "dial indicator"]),
    ("fea_", "Mesh-independent confirmation by load test.", ["test rig", "dial indicator"]),
    ("freq", "Tap/shaker test and read the first resonance.", ["accelerometer", "impact hammer or shaker", "FFT analyzer"]),
    ("modal", "Tap/shaker test and read the first resonance.", ["accelerometer", "impact hammer or shaker", "FFT analyzer"]),
    ("temp_margin", "Run at the stated heat load and measure steady temperature.", ["thermocouples", "DAQ", "heat source"]),
    ("max_temp", "Run at the stated heat load and measure steady temperature.", ["thermocouples", "DAQ", "heat source"]),
    ("clearance", "Assemble with the real mating parts and check fit/clearance.", ["calipers or feeler gauges", "the mating parts"]),
    ("fit", "Measure the produced features against the fit limits.", ["calipers/micrometer", "pin or plug gauges"]),
    ("gap", "Assemble and measure the gap.", ["feeler gauges", "calipers"]),
    ("wall", "Measure wall thickness on a cut or with a gauge.", ["calipers / ball micrometer"]),
    ("hole", "Measure hole diameter and position.", ["calipers", "pin gauges"]),
    ("_mm", "Measure the stated dimension on the produced part.", ["calipers / micrometer"]),
    ("volume", "Measure by displacement or compute from measured dimensions.", ["calipers", "graduated container"]),
]
_CERT = ("Review by an accredited test laboratory or certification body for the stated standard.", ["accredited lab / certification body"])
_GENERIC = ("Define a measurement procedure with the owner of this requirement; no method is predefined for this metric.", ["to be defined"])


def _method(metric: str, evidence: Evidence | None) -> tuple[str, list[str]]:
    m = metric.lower()
    if m.startswith("rate"):
        m = "@rate"
    if evidence == Evidence.NEEDS_CERTIFICATION:
        return _CERT
    for key, how, eq in _TABLE:
        if key in m:
            return how, eq
    return _GENERIC


def _criteria(r: Requirement) -> str:
    tol = f" (tolerance +/-{r.tolerance:g}{r.unit})" if r.tolerance else ""
    return f"{r.metric} {r.comparator} {r.target:g}{(' ' + r.unit) if r.unit else ''}{tol}"


def plan_items(requirements: list[Requirement], measurements: list[Measurement], manual_checks: list | None = None) -> list[dict]:
    """Deterministic item list. kind: bench (needs a physical test), software (software evidence, optional confirmation), fix (fails in software)."""
    rep = validate(list(requirements), list(measurements))
    items: list[dict] = []
    covered = set()
    for f in rep.findings:
        r, m = f.requirement, f.measurement
        covered.add(r.metric)
        ev = m.evidence if m else None
        if f.status == "pass":
            kind, why = "software", f"{ev.value} in software ({m.source}); confirmation on the bench is recommended, not required by this plan"
        elif f.status == "fail":
            kind, why = "fix", f"FAILS in software ({m.value:g}); fix the design before spending bench time"
        elif m is None:
            kind, why = "bench", "not measured by Oresme"
        else:
            kind, why = "bench", f"evidence class {ev.value}: software cannot settle it ({m.source})"
        how, eq = _method(r.metric, ev)
        items.append({"source": r.id, "text": r.text, "kind": kind, "evidence": ev.value if ev else "none", "why": why, "method": how, "equipment": eq,
                      "criteria": _criteria(r)})
    for m in sorted(measurements, key=lambda x: x.metric):
        if m.evidence in BENCH_EVIDENCE and m.metric not in covered:
            how, eq = _method(m.metric, m.evidence)
            items.append({"source": f"ledger:{m.metric}", "text": f"ledger value {m.metric} = {m.value:g}", "kind": "bench", "evidence": m.evidence.value,
                          "why": f"evidence class {m.evidence.value} ({m.source}); no requirement binds it", "method": how, "equipment": eq,
                          "criteria": "no pass criterion in the spec: the owner must state one"})
    for i, mc in enumerate(manual_checks or [], 1):
        text = mc.get("text", "") if isinstance(mc, dict) else str(mc)
        reason = mc.get("reason", "") if isinstance(mc, dict) else ""
        low = text.lower()
        cert = any(w in low for w in ("food", "biocompat", "medical", "ce ", "ul ", "iec", "emc", "certif"))
        how, eq = _CERT if cert else _GENERIC
        items.append({"source": f"manual:{i}", "text": text, "kind": "bench", "evidence": "needs_certification" if cert else "needs_physical_test",
                      "why": f"stated manual check, not verifiable by software{(': ' + reason) if reason else ''}", "method": how, "equipment": eq,
                      "criteria": "as stated in the check; the spec carries no numeric criterion"})
    return items


def render(requirements: list[Requirement], measurements: list[Measurement], manual_checks: list | None = None, title: str = "", design: str = "") -> str:
    items = plan_items(requirements, measurements, manual_checks)
    o = [f"# Test plan{(': ' + title) if title else ''}", "",
         f"Generated deterministically from the requirement list and the measurement ledger{(' (design ' + design + ')') if design else ''}. "
         "No test in this plan has been run. Pass criteria are copied from the spec. Methods and equipment come from a fixed keyword table "
         "(generic starting points, not vendor or standards advice); adapt them to the real part and have a qualified engineer review.", ""]
    n = 0
    for kind, head in (("bench", "Bench / physical tests required"), ("fix", "Failing in software: fix first, then test"),
                       ("software", "Covered by software evidence (optional bench confirmation)")):
        sel = [i for i in items if i["kind"] == kind]
        o += [f"## {head} ({len(sel)})", ""]
        if not sel:
            o += ["- none", ""]
        for it in sel:
            n += 1
            o += [f"### T{n}. {it['source']}: {it['text']}", f"- evidence: {it['evidence']}; {it['why']}",
                  f"- method: {it['method']}", f"- equipment: {', '.join(it['equipment'])}", f"- pass criteria (from spec): {it['criteria']}", ""]
    eq = sorted({e for it in items if it["kind"] == "bench" for e in it["equipment"]})
    o += ["## Equipment list (bench tests only)", ""] + ([f"- {e}" for e in eq] or ["- none"]) + [""]
    return "\n".join(o)
