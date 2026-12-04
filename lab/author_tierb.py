import json, sys
sys.path.insert(0, "lab")
from pathlib import Path
import tierb_defs as T
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate

LAB = Path("lab"); CIRC = LAB / "references" / "circuits"
R = lambda i, t, m, c, v: {"id": i, "text": t, "metric": m, "comparator": c, "target": v, "tolerance": 0}
FRAME = "Interface nets are fixed by the fixture (listed above). Name your own internal nets freely. Pin numbers, not names."
TASKS = [
 ("ce-amp-v1", "TB1", T.CE_DUT, T.CE_FIX, {"R": 0.01, "C": 0.2, "BF": 0.5},
  "Design a single-supply common-emitter style amplifier between IN and OUT using exactly ONE NPN transistor (Transistor_BJT:Q_NPN_EBC; generic model, current gain "
  "anywhere from 100 to 300) on the +12 V rail VP. The signal source has a 10 kohm series resistance and the load on OUT is 100 kohm (both in the fixture), "
  "so input loading matters: voltage gain measured from the SOURCE to OUT at 1 kHz must be between 10.5 dB and 13 dB, and the transistor's collector DC voltage must stay between 5.5 V and 7.5 V, at every tolerance corner. "
  "Use standard E24 values only; resistors are 1% parts, capacitors 20%, transistor gain varies +/-50%.",
  [R("R1", "1 kHz gain from the source >= 10.5 dB at every corner", "wc:ac:OUT:gain_db@1000:min", ">=", 10.5),
   R("R2", "1 kHz gain from the source <= 13 dB at every corner", "wc:ac:OUT:gain_db@1000:max", "<=", 13.0),
   R("R3", "collector DC >= 5.5 V at every corner", "wc:op:v(C):min", ">=", 5.5), R("R4", "collector DC <= 7.5 V at every corner", "wc:op:v(C):max", "<=", 7.5)]),
 ("bridge-rectifier-v1", "TB2", T.RECT_DUT, T.RECT_FIX, {"C": 0.2},
  "Design a full-wave rectifier with a reservoir capacitor from the 12 V-peak 50 Hz source on ACP/ACN to OUT, feeding the fixed 120 ohm load. Diodes: Device:D (generic small-signal model). "
  "In steady state (t = 0.2 to 0.3 s) the mean OUT voltage must be at least 9.3 V and the peak-to-peak ripple at most 0.3 V at every tolerance corner "
  "(capacitors are +/-20% parts). Standard E24 values only.",
  [R("R1", "mean output >= 9.3 V at every corner", "wc:tran:OUT:mean_v:min", ">=", 9.3), R("R2", "ripple <= 0.3 V p-p at every corner", "wc:tran:OUT:ripple_pp_v:max", "<=", 0.3)]),
 ("twin-t-notch-v1", "TB3", T.NOTCH_DUT, T.NOTCH_FIX, {"R": 0.01, "C": 0.05},
  "Design a passive RC notch filter between IN and OUT (the OUT node is lightly loaded: 10 Mohm in the fixture) that attenuates every frequency from 49 Hz to 51 Hz by at least 26 dB "
  "at every tolerance corner, leaves the 1 kHz region within 1 dB of 0 dB, and loses no more than 3 dB at 10 Hz. Standard E24 values only; resistors 1%, capacitors 5%.",
  [R("R1", "49-51 Hz at least 26 dB down at every corner", "wc:ac:OUT:max_gain_db@49-51:max", "<=", -26),
   R("R2", "gain near 1 kHz within 1 dB of 0 dB at every corner", "wc:ac:OUT:peak_gain_db:min", ">=", -1.0),
   R("R3", "gain at 10 Hz >= -3 dB at every corner", "wc:ac:OUT:dc_gain_db:min", ">=", -3.0)]),
]
for tid, cid, dut, fix, tol, objective, reqs in TASKS:
    spec = {"objective": objective, "discipline": "electronics", "material": "PLA", "frame_note": FRAME, "requirements": reqs,
            "sim": {**fix, "e_series": "E24", "tolerances": tol}}
    sp = spec_from_dict(spec)
    st = DesignState(sp, get_material("PLA"), Path("/tmp/tbauth") / tid)
    box = ElecBox(st, ProjectHistory(Path("/tmp/tbauth") / tid))
    script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    st.script = script
    erc = box.t_erc(); box.t_simulate(); box.t_worst_case()
    rep = validate(sp.requirements + gate_requirements(sp), st.current_measurements())
    print(tid, "reference passes spec+gates:", rep.all_pass, [(f.requirement.id, f.status, None if not f.measurement else round(f.measurement.value, 3)) for f in rep.failures()], "|", erc[:90])
    if not rep.all_pass:
        continue
    (CIRC / f"{cid}.dut.json").write_text(script)
    task = {"id": tid, "discipline": "electronics", "version": 1, "contamination_risk": "medium",
            "fairness_note": "Textbook reference built from standard design formulas and verified in simulation; not a manufacturer-published component set.",
            "derivation": {"reference_note": "values chosen by the harness author from standard bias / rectifier / twin-T formulas; spec windows set just outside the reference's worst-case range"},
            "reference": {"id": f"circuit-{cid}", "name": f"tier-B reference {cid}", "urls": ["https://example.invalid/oresme-internal"], "files": [f"circuits/{cid}.dut.json"]}, "spec": spec}
    (LAB / "tasks" / tid).mkdir(parents=True, exist_ok=True)
    (LAB / "tasks" / tid / "task.json").write_text(json.dumps(task, indent=1))
