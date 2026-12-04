"""Author electronics lab tasks from verified reference circuits (run from repo root with the venv python).
Objectives are FUNCTIONAL: they never name the topology or the source. Requirements come from published specs."""
import json
from pathlib import Path

from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.lab.pipeline import measure_circuit
from oresme.calc.materials import get_material

LAB = Path("lab")
CIRC = LAB / "references" / "circuits"
R = lambda i, t, m, c, v, tol=0: {"id": i, "text": t, "metric": m, "comparator": c, "target": v, "tolerance": tol}
TASKS = {
 "C1": ("rc-lowpass", "Design a passive first-order low-pass filter from IN to OUT: -3 dB corner at 1 kHz (within 5%), unity gain at low frequency, "
        "at least 19 dB attenuation at 10 kHz. No active parts.",
        [R("R1", "corner 1 kHz +/-5%", "ac:OUT:f3db_hz", "==", 1000, 50), R("R2", "low-frequency gain within 0.5 dB of 0 dB", "ac:OUT:dc_gain_db", ">=", -0.5),
         R("R3", "at least 19 dB down at 10 kHz", "ac:OUT:gain_db@10000", "<=", -19)]),
 "C4": ("lossy-integrator", "Design an inverting stage from IN to OUT that integrates above its corner: DC gain magnitude 20 dB (within 0.5 dB) and "
        "-3 dB corner at 159 Hz (within 5%). Uses the generic op-amp on the fixture supplies VP/VN.",
        [R("R1", "DC gain magnitude 20 dB +/-0.5", "ac:OUT:dc_gain_db", "==", 20, 0.5), R("R2", "corner 159 Hz +/-5%", "ac:OUT:f3db_hz", "==", 159, 8)]),
 "C5": ("maxflat-lowpass-2nd", "Design a unity-gain second-order maximally-flat (Butterworth) low-pass from IN to OUT with a 1 kHz -3 dB corner (within 5%), "
        "no peaking above the low-frequency gain, and at least 36 dB attenuation at 10 kHz. Uses the generic op-amp on VP/VN.",
        [R("R1", "corner 1 kHz +/-5%", "ac:OUT:f3db_hz", "==", 1000, 50), R("R2", "unity low-frequency gain +/-0.5 dB", "ac:OUT:dc_gain_db", "==", 0, 0.5),
         R("R3", "no peaking: peak within 0.3 dB of DC gain", "ac:OUT:peak_gain_db", "<=", 0.3), R("R4", "at least 36 dB down at 10 kHz", "ac:OUT:gain_db@10000", "<=", -36)]),
 "C6": ("noninv-gain-11", "Design a non-inverting amplifier from IN to OUT with a voltage gain of 20.8 dB (11 V/V, within 0.5 dB) and a -3 dB bandwidth of at least 50 kHz. "
        "Uses the generic op-amp on VP/VN.",
        [R("R1", "gain 20.8 dB +/-0.5", "ac:OUT:dc_gain_db", "==", 20.8, 0.5), R("R2", "bandwidth >= 50 kHz", "ac:OUT:f3db_hz", ">=", 50000)]),
}
FRAME = "Interface nets (fixed by the fixture): IN (stimulus), OUT (measured), GND, VP (+5 V), VN (-5 V). Name your own internal nets freely. Pin numbers, not names."

for cid, (slug, objective, reqs) in TASKS.items():
    d = json.loads((CIRC / f"{cid}.json").read_text())
    ckt = d["circuit"]
    src = {p["ref"] for p in ckt["parts"] if p["lib"].startswith(("Simulation_SPICE:V", "Simulation_SPICE:I"))}
    fixture_parts = [p for p in ckt["parts"] if p["ref"] in src]
    dut_parts = [p for p in ckt["parts"] if p["ref"] not in src]
    fx_nets, dut_nets = {}, {}
    for net, pins in ckt["nets"].items():
        f = [x for x in pins if x.split(".")[0] in src]
        t = [x for x in pins if x.split(".")[0] not in src]
        if f: fx_nets[net] = f
        if t: dut_nets[net] = t
    dut = {"parts": dut_parts, "nets": dut_nets}
    probes = dict(d["probes"]); probes["ac_in"] = "IN"
    sim = {"fixture": {"parts": fixture_parts, "nets": fx_nets, "power_flags": sorted(fx_nets)}, "analysis": d["analysis"], "probes": probes}
    spec = {"objective": objective, "discipline": "electronics", "material": "PLA", "frame_note": FRAME, "requirements": reqs, "sim": sim}
    ref_script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    (CIRC / f"{cid}.dut.json").write_text(ref_script)
    ms = measure_circuit(ref_script, spec_from_dict(spec), Path("/tmp/author_c") / cid)
    rep = validate(spec_from_dict(spec).requirements, ms)
    ok = rep.all_pass
    print(cid, slug, "reference passes own spec:", ok, {f.requirement.id: (f.status, round(f.measurement.value, 3) if f.measurement else None) for f in rep.findings})
    if not ok:
        continue
    task = {"id": f"{slug}-v1", "discipline": "electronics", "version": 1, "contamination_risk": d.get("contamination_risk", "unknown"),
            "fairness_note": "Reference is a textbook design whose component values come from standard design formulas; its spec was verified by simulation. "
                             "It is NOT a manufacturer-published component set (the source app notes were not read in full).",
            "derivation": {"published_spec": d["published_spec"], "reference_measured": d.get("measured"), "source_url": d["source_url"], "source_note": d["source_note"]},
            "reference": {"id": f"circuit-{cid}", "name": d["title"], "urls": [d["source_url"]], "files": [f"circuits/{cid}.dut.json"]}, "spec": spec}
    (LAB / "tasks" / task["id"]).mkdir(parents=True, exist_ok=True)
    (LAB / "tasks" / task["id"] / "task.json").write_text(json.dumps(task, indent=1))
