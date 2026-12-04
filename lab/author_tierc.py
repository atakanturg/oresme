"""Tier-C electronics: two-stage amplifier (BJT common-emitter + op-amp non-inverting stage, single supply), worst-case over tolerances."""
import json, sys
sys.path.insert(0, "lab")
from pathlib import Path
import tierb_defs as T
from tierb_defs import P, R_, C_, Q_
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate

LAB = Path("lab"); TID = "twostage-amp-v1"
DUT = {"parts": [P("R1", R_, "47k"), P("R2", R_, "10k"), P("RC", R_, "4.7k"), P("RE1", R_, "470"), P("RE2", R_, "750"),
                 P("CIN", C_, "10u"), P("CE", C_, "100u"), P("Q1", Q_, ""), P("C1", C_, "10u"),
                 P("RB1", R_, "100k"), P("RB2", R_, "100k"), P("U1", "Simulation_SPICE:OPAMP", ""),
                 P("RF", R_, "10k"), P("RG", R_, "1k"), P("CG", C_, "100u"), P("C2", C_, "10u")],
       "nets": {"VP": ["R1.1", "RC.1", "RB1.1", "U1.3"], "GND": ["R2.2", "CE.2", "RE2.2", "RB2.2", "CG.2", "U1.4"],
                "B": ["R1.2", "R2.1", "CIN.2", "Q1.2"], "C": ["RC.2", "Q1.3", "C1.1"], "E": ["Q1.1", "RE1.1"],
                "E2": ["RE1.2", "RE2.1", "CE.1"], "IN": ["CIN.1"], "N": ["C1.2", "RB1.2", "RB2.1", "U1.1"],
                "FB": ["U1.2", "RF.2", "RG.1"], "G2": ["RG.2", "CG.1"], "MID": ["U1.5", "RF.1", "C2.1"], "OUT": ["C2.2"]}}
FIX = {"fixture": {"parts": [P("VCC", T.V_, "12"), P("VS", T.V_, "AC 1"), P("RS", R_, "10k"), P("RL", R_, "100k")],
                   "nets": {"VP": ["VCC.1"], "GND": ["VCC.2", "VS.2", "RL.2"], "SRC": ["VS.1", "RS.1"], "IN": ["RS.2"], "OUT": ["RL.1"]},
                   "power_flags": ["VP", "GND", "SRC"]},
       "analysis": [".ac dec 50 10 1meg"],
       "probes": {"ac": ["OUT"], "ac_in": "SRC", "gains_at_hz": [1000, 20000], "op_voltages": ["C", "MID"]}}
TOL = {"R": 0.01, "C": 0.2, "BF": 0.5}
R = lambda i, t, m, c, v: {"id": i, "text": t, "metric": m, "comparator": c, "target": v, "tolerance": 0}


def measure(reqs):
    spec = {"objective": "x", "discipline": "electronics", "material": "PLA", "frame_note": "", "requirements": reqs,
            "sim": {**FIX, "e_series": "E24", "tolerances": TOL}}
    sp = spec_from_dict(spec)
    st = DesignState(sp, get_material("PLA"), Path("/tmp/tc") / TID)
    box = ElecBox(st, ProjectHistory(Path("/tmp/tc") / TID))
    st.script = json.dumps({"circuit": DUT, "analysis": [], "probes": {}}, sort_keys=True)
    erc = box.t_erc(); box.t_simulate(); box.t_worst_case()
    return sp, st, erc


sp, st, erc = measure([R("R0", "probe", "is_valid", "==", 1)])
ms = {m.metric: m.value for m in st.current_measurements()}
print(erc[:120])
for k in ("wc:ac:OUT:gain_db@1000:min", "wc:ac:OUT:gain_db@1000:max", "wc:ac:OUT:gain_db@20000:min", "wc:op:v(C):min", "wc:op:v(C):max", "wc:op:v(MID):min", "wc:op:v(MID):max", "ac:OUT:gain_db@1000"):
    print(k, round(ms.get(k, float("nan")), 3))
g_lo, g_hi = ms["wc:ac:OUT:gain_db@1000:min"], ms["wc:ac:OUT:gain_db@1000:max"]
c_lo, c_hi = ms["wc:op:v(C):min"], ms["wc:op:v(C):max"]
m_lo, m_hi = ms["wc:op:v(MID):min"], ms["wc:op:v(MID):max"]
f20 = ms["wc:ac:OUT:gain_db@20000:min"]
if "--write" in sys.argv:
    lo, hi = g_lo - 1.0, g_hi + 1.0
    reqs = [R("R1", f"1 kHz gain from the source >= {lo:.1f} dB at every corner", "wc:ac:OUT:gain_db@1000:min", ">=", round(lo, 1)),
            R("R2", f"1 kHz gain from the source <= {hi:.1f} dB at every corner", "wc:ac:OUT:gain_db@1000:max", "<=", round(hi, 1)),
            R("R3", f"the 20 kHz gain stays within 3 dB below... >= {f20 - 1.0:.1f} dB at every corner", "wc:ac:OUT:gain_db@20000:min", ">=", round(f20 - 1.0, 1)),
            R("R4", "collector DC >= 5.5 V at every corner", "wc:op:v(C):min", ">=", 5.5), R("R5", "collector DC <= 7.5 V at every corner", "wc:op:v(C):max", "<=", 7.5),
            R("R6", "op-amp output DC stays inside the rails with headroom: >= 3 V at every corner", "wc:op:v(MID):min", ">=", 3.0),
            R("R7", "op-amp output DC <= 9 V at every corner", "wc:op:v(MID):max", "<=", 9.0)]
    objective = ("Design a two-stage single-supply amplifier between IN and OUT on the +12 V rail VP: stage 1 is a common-emitter transistor stage using exactly ONE NPN "
                 "(Transistor_BJT:Q_NPN_EBC; current gain anywhere from 100 to 300); stage 2 is a non-inverting op-amp stage (Simulation_SPICE:OPAMP: 1=+in, 2=-in, 3=V+, 4=V-, 5=out; "
                 "powered from VP and GND) whose AC gain is about 11 while its DC gain is 1, so its output rests near mid-supply; couple the stages and the output with capacitors. "
                 "The signal source has 10 kohm series resistance and the load on OUT is 100 kohm (both in the fixture). Overall small-signal voltage gain from the SOURCE to OUT at 1 kHz must be "
                 f"between {lo:.1f} dB and {hi:.1f} dB at every tolerance corner, the 20 kHz gain at least {f20 - 1.0:.1f} dB, the transistor collector DC between 5.5 V and 7.5 V and the op-amp output DC "
                 "between 3 V and 9 V. Standard E24 values only; resistors are 1% parts, capacitors 20%, transistor gain varies +/-50%.")
    spec = {"objective": objective, "discipline": "electronics", "material": "PLA",
            "frame_note": "Interface nets are fixed by the fixture (listed above). Name your own internal nets freely. Pin numbers, not names.",
            "requirements": reqs, "sim": {**FIX, "e_series": "E24", "tolerances": TOL}}
    sp2, st2, _ = measure(reqs)
    have = {m.metric for m in st2.current_measurements()}
    rep = validate(sp2.requirements + [r for r in gate_requirements(sp2) if r.metric in have], st2.current_measurements())
    print("reference passes spec+gates:", rep.all_pass, [(f.requirement.id, f.status) for f in rep.failures()])
    if rep.all_pass:
        script = json.dumps({"circuit": DUT, "analysis": [], "probes": {}}, sort_keys=True)
        (LAB / "references" / "circuits" / "TC1.dut.json").write_text(script)
        task = {"id": TID, "discipline": "electronics", "version": 1, "contamination_risk": "medium",
                "fairness_note": "Textbook two-stage reference built from standard formulas and verified in simulation; spec windows are set 1 dB outside its worst-case range. Not a manufacturer component set.",
                "derivation": {"reference_note": "windows from the reference's own worst-case simulation +/-1 dB"},
                "reference": {"id": "circuit-TC1", "name": "tier-C reference TC1", "urls": ["https://example.invalid/oresme-internal"], "files": ["circuits/TC1.dut.json"]},
                "spec": spec}
        (LAB / "tasks" / TID).mkdir(parents=True, exist_ok=True)
        (LAB / "tasks" / TID / "task.json").write_text(json.dumps(task, indent=1))
        print("written")
