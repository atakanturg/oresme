"""v2 electronics tasks: same functions as v1, but E24 parts + tolerances; requirements bind on worst-case corners."""
import json, copy
from pathlib import Path
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate
from oresme.tools.eseries import nearest, parse_value

LAB = Path("lab"); CIRC = LAB / "references" / "circuits"
R = lambda i, t, m, c, v: {"id": i, "text": t, "metric": m, "comparator": c, "target": v, "tolerance": 0}
V2 = {
 "rc-lowpass": ("C1", [R("R1", "corner >= 900 Hz at every tolerance corner", "wc:ac:OUT:f3db_hz:min", ">=", 900), R("R2", "corner <= 1100 Hz at every corner", "wc:ac:OUT:f3db_hz:max", "<=", 1100),
                        R("R3", "at least 18 dB down at 10 kHz at every corner", "wc:ac:OUT:gain_db@10000:max", "<=", -18), R("R4", "low-frequency gain >= -0.5 dB", "wc:ac:OUT:dc_gain_db:min", ">=", -0.5)]),
 "lossy-integrator": ("C4", [R("R1", "DC gain magnitude >= 19.5 dB at every corner", "wc:ac:OUT:dc_gain_db:min", ">=", 19.5), R("R2", "DC gain magnitude <= 20.5 dB", "wc:ac:OUT:dc_gain_db:max", "<=", 20.5),
                             R("R3", "corner >= 145 Hz at every corner", "wc:ac:OUT:f3db_hz:min", ">=", 145), R("R4", "corner <= 175 Hz at every corner", "wc:ac:OUT:f3db_hz:max", "<=", 175)]),
 "maxflat-lowpass-2nd": ("C5", [R("R1", "corner >= 930 Hz at every corner", "wc:ac:OUT:f3db_hz:min", ">=", 930), R("R2", "corner <= 1100 Hz at every corner", "wc:ac:OUT:f3db_hz:max", "<=", 1100),
                                R("R3", "low-frequency gain within +/-0.5 dB", "wc:ac:OUT:dc_gain_db:min", ">=", -0.5), R("R4", "peaking <= 0.5 dB at every corner", "wc:ac:OUT:peak_gain_db:max", "<=", 0.5),
                                R("R5", "at least 37 dB down at 10 kHz at every corner", "wc:ac:OUT:gain_db@10000:max", "<=", -37)]),
 "noninv-gain-11": ("C6", [R("R1", "gain >= 20.3 dB at every corner", "wc:ac:OUT:dc_gain_db:min", ">=", 20.3), R("R2", "gain <= 21.3 dB at every corner", "wc:ac:OUT:dc_gain_db:max", "<=", 21.3),
                          R("R3", "bandwidth >= 50 kHz at every corner", "wc:ac:OUT:f3db_hz:min", ">=", 50000)]),
}
SUFFIX = (" Every R, C and L must be a standard E24 value; resistors are 1% and capacitors 5% parts, and the requirements must hold at every "
          "tolerance corner (use the worst_case tool).")
for slug, (cid, reqs) in V2.items():
    t = json.loads((LAB / "tasks" / f"{slug}-v1" / "task.json").read_text())
    d = json.loads((CIRC / f"{cid}.dut.json").read_text())
    for p in d["circuit"]["parts"]:
        if p["lib"] in ("Device:R", "Device:C", "Device:L"):
            p["value"] = repr(nearest(parse_value(p["value"])))
    (CIRC / f"{cid}.e24.dut.json").write_text(json.dumps(d, sort_keys=True))
    t["id"], t["version"] = f"{slug}-v2", 2
    t["spec"]["objective"] += SUFFIX
    t["spec"]["requirements"] = reqs
    t["spec"]["sim"]["e_series"] = "E24"; t["spec"]["sim"]["tolerances"] = {"R": 0.01, "C": 0.05}
    t["reference"]["files"] = [f"circuits/{cid}.e24.dut.json"]
    t["derivation"]["note"] = "v2: reference values rounded to the nearest E24 value; windows chosen so the rounded reference passes at all corners"
    spec = spec_from_dict(t["spec"])
    st = DesignState(spec, get_material("PLA"), Path("/tmp/v2") / slug)
    box = ElecBox(st, ProjectHistory(Path("/tmp/v2") / slug))
    st.script = json.dumps(d | {"analysis": [], "probes": {}}, sort_keys=True)
    box.t_erc(); box.t_simulate(); box.t_worst_case()
    have = {m.metric for m in st.current_measurements()}
    rep = validate(spec.requirements + [r for r in gate_requirements(spec)], st.current_measurements())
    print(slug, "reference passes spec + gates:", rep.all_pass, [(f.requirement.id, f.status) for f in rep.failures()])
    if rep.all_pass:
        (LAB / "tasks" / t["id"]).mkdir(exist_ok=True)
        (LAB / "tasks" / t["id"] / "task.json").write_text(json.dumps(t, indent=1))
