"""Chip-level power/analog lab tasks (buck 5V->3V3, filtered LDO supply, 3-op-amp instrumentation amp, 12-bit ADC driver).
References are datasheet-formula designs on harness catalogue macro-models (behavioral, datasheet-typical numbers, ASSUMED); spec windows are set around the
reference's own simulation. Run `python lab/author_power.py [--write]` from the repo root."""
import json, sys
sys.path.insert(0, "lab")
from pathlib import Path
import power_defs as D
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate

LAB = Path("lab")
R = lambda i, t, m, c, v: {"id": i, "text": t, "metric": m, "comparator": c, "target": v, "tolerance": 0}


def measure(tid, dut, sim, reqs, tools):
    sp = spec_from_dict({"objective": "x", "discipline": "electronics", "material": "PLA", "frame_note": "", "requirements": reqs, "sim": sim})
    tmp = Path("/tmp/pw_author") / tid
    st = DesignState(sp, get_material("PLA"), tmp)
    box = ElecBox(st, ProjectHistory(tmp))
    st.script = json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True)
    erc = box.t_erc()
    for t in tools:
        getattr(box, t)()
    return sp, st, erc


def finish(tid, dut, sim, reqs, tools, objective, note, write):
    sp, st, erc = measure(tid, dut, sim, reqs, tools)
    have = {m.metric for m in st.current_measurements()}
    missing = [r["metric"] for r in reqs if r["metric"] not in have]
    rep = validate(sp.requirements + [r for r in gate_requirements(sp) if r.metric in have], st.current_measurements())
    print(tid, "reference passes spec+gates:", rep.all_pass, [(f.requirement.id, f.status) for f in rep.failures()], "missing:", missing, erc[:70])
    if write and rep.all_pass:
        ref = f"{tid.split('-v')[0]}.dut.json"
        (LAB / "references" / "circuits" / ref).write_text(json.dumps({"circuit": dut, "analysis": [], "probes": {}}, sort_keys=True))
        task = {"id": tid, "discipline": "electronics", "version": 1, "contamination_risk": "medium",
                "fairness_note": note + " IC models are behavioral macro-models from datasheet-typical numbers (assumed), not vendor models; ratings are datasheet-typical (assumed).",
                "derivation": {"reference_note": "windows from the reference's own simulation with margin"},
                "reference": {"id": f"circuit-{tid}", "name": f"{tid} reference", "urls": ["https://example.invalid/oresme-internal"], "files": [f"circuits/{ref}"]},
                "spec": {"objective": objective, "discipline": "electronics", "material": "PLA",
                         "frame_note": "Interface nets are fixed by the fixture. Name your own internal nets freely. Pin numbers, not names.", "requirements": reqs, "sim": sim}}
        (LAB / "tasks" / tid).mkdir(parents=True, exist_ok=True)
        (LAB / "tasks" / tid / "task.json").write_text(json.dumps(task, indent=1))
        print("written", tid)
    return st


def vals(st):
    return {m.metric: m.value for m in st.current_measurements()}


def main(write):
    # ---------------- buck
    sim = {**D.BUCK_FIX, "e_series": "E24", "mc": {"n": 12, "seed": 3, "tolerances": {"R": 0.01, "C": 0.2, "L": 0.2}, "dist": "gauss"}}
    sp, st, _ = measure("buck-5v-3v3-v1", D.BUCK_DUT, sim, [R("R0", "p", "is_valid", "==", 1)], ["t_simulate", "t_monte_carlo"])
    v = vals(st)
    print({k: round(x, 3) for k, x in v.items() if k.startswith(("pwr", "mc:pwr:ripple", "mc:pwr:eff", "rate"))})
    reqs = [R("R1", "efficiency >= 85 % at the 0.3 A operating point (time-averaged Pout/Pin)", "pwr:efficiency_pct", ">=", 85),
            R("R2", "output ripple < 50 mV peak-to-peak at 0.3 A", "pwr:ripple_mv", "<=", 50),
            R("R3", "mean output >= 3.234 V (3.3 V -2 %)", "pwr:vout_mean_v", ">=", 3.234), R("R4", "mean output <= 3.366 V (3.3 V +2 %)", "pwr:vout_mean_v", "<=", 3.366),
            R("R5", "load step 0.3 -> 0.5 A: undershoot <= 150 mV", "pwr:step_undershoot_mv", "<=", 150),
            R("R6", "load step: output back within 0.5 % after <= 300 us", "pwr:step_settle_us", "<=", 300),
            R("R7", "start-up overshoot <= 10 %", "pwr:startup_overshoot_pct", "<=", 10),
            R("R8", "Monte-Carlo (12 seeded samples, R 1 %, C 20 %, L 20 %): ripple <= 60 mV", "mc:pwr:ripple_mv:max", "<=", 60),
            R("R9", "Monte-Carlo: efficiency >= 82 %", "mc:pwr:efficiency_pct:min", ">=", 82)]
    obj = ("Design a 5 V -> 3.3 V buck converter around the LM2596S-ADJ-like regulator IC (Regulator_Switching:LM2596S-ADJ: 1=VIN, 2=SW, 3=GND, 4=FB, 5=ON/OFF; "
           "internal 150 kHz switch, FB reference 1.23 V; the IC is a behavioral macro-model) with external inductor (Device:L_Iron), catch diode (Device:D_Schottky) and "
           "polarized capacitors (Device:C_Polarized). The fixture supplies 5 V on VIN and a load current on VOUT that steps 0.3 A -> 0.5 A. Requirements: efficiency >= 85 % at "
           "0.3 A, ripple < 50 mV pp, mean output 3.3 V +/-2 %, load-step undershoot <= 150 mV and settling <= 300 us, start-up overshoot <= 10 %, ripple/efficiency still met over "
           "seeded component-tolerance sampling, and no part may exceed its rating (inductor saturation, diode, switch current, capacitor voltage). Standard E24 values only.")
    finish("buck-5v-3v3-v1", D.BUCK_DUT, sim, reqs, ["t_simulate", "t_monte_carlo"], obj, "Datasheet-formula buck design (D=Vout/Vin, L from ripple current, Cout from ESR/ripple).", write)
    # ---------------- ldo
    sim = {**D.LDO_FIX, "e_series": "E24", "temps": [-40, 25, 85], "ambient_c": 40.0}
    reqs = [R("R1", "mean output >= 3.234 V at 50 mA", "pwr:vout_mean_v", ">=", 3.234), R("R2", "mean output <= 3.366 V at 50 mA", "pwr:vout_mean_v", "<=", 3.366),
            R("R3", "output 3.3 V +/-2 % over the whole 0-500 mA sweep (max deviation <= 2 %)", "sweep:vout_dev_pct", "<=", 2.0),
            R("R4", "ripple < 1 mV pp with 0.3 V pp / 100 kHz ripple on the raw 5 V rail", "pwr:ripple_mv", "<=", 1.0),
            R("R5", "load step 50 -> 500 mA: undershoot <= 50 mV", "pwr:step_undershoot_mv", "<=", 50),
            R("R6", "output >= 3.2 V over -40..85 C", "temp:pwr:vout_mean_v:min", ">=", 3.2)]
    obj = ("Build a filtered 3.3 V supply from a noisy 5 V rail (fixture: 5 V + 0.3 V amplitude 100 kHz ripple on VRAW): an LC/RC pre-filter in front of an "
           "AMS1117-3.3-like LDO (Regulator_Linear:AMS1117-3.3: 1=GND, 2=OUT, 3=IN; dropout ~1.1 V at 0.8 A, behavioral macro-model) with polarized capacitors. Output 3.3 V +/-2 % over 0-500 mA, "
           "ripple < 1 mV pp, load-step undershoot <= 50 mV, >= 3.2 V from -40 to 85 C, and the regulator must stay within input voltage, current and junction-temperature "
           "ratings at 40 C ambient (theta-JA 90 K/W). Standard E24 values only.")
    finish("ldo-filtered-supply-v1", D.LDO_DUT, sim, reqs, ["t_simulate", "t_temp_sweep"], obj, "Datasheet LDO typical application with an LC pre-filter.", write)
    # ---------------- instrumentation amp
    sim = {**D.INAMP_FIX, "e_series": "E24", "tolerances": {"R": 0.001}}
    sp, st, _ = measure("instrumentation-amp-v1", D.INAMP_DUT, sim, [R("R0", "p", "is_valid", "==", 1)], ["t_simulate", "t_worst_case"])
    v = vals(st); print({k: round(x, 3) for k, x in v.items() if "gain_db@1000" in k or "cmrr" in k})
    lo, hi = v["wc:ac:OUT:gain_db@1000:min"] - 0.1, v["wc:ac:OUT:gain_db@1000:max"] + 0.1
    cm = v["wc:der:cmrr_db:min"] - 3
    reqs = [R("R1", f"differential gain at 1 kHz >= {lo:.1f} dB at every 0.1 % resistor corner", "wc:ac:OUT:gain_db@1000:min", ">=", round(lo, 1)),
            R("R2", f"differential gain at 1 kHz <= {hi:.1f} dB at every corner", "wc:ac:OUT:gain_db@1000:max", "<=", round(hi, 1)),
            R("R3", f"CMRR at 1 kHz >= {cm:.0f} dB at every corner (differential gain minus common-mode gain)", "wc:der:cmrr_db:min", ">=", round(cm))]
    obj = ("Design a 3-op-amp instrumentation amplifier (two TL072-like input buffers Simulation_SPICE:OPAMP value TL072 + a unity difference stage) with differential gain 10 (20 dB) between the fixture "
           "inputs INP and INN, output on OUT, +/-12 V supplies on VCC/VEE (GND is mid-rail) supplied by the fixture, 10 k load. Gain at 1 kHz between "
           f"{lo:.1f} and {hi:.1f} dB and CMRR >= {cm:.0f} dB at every corner of 0.1 % resistor tolerance (the harness measures differential and common-mode gain in two fixture variants). "
           "Standard E24 values only; add supply decoupling.")
    finish("instrumentation-amp-v1", D.INAMP_DUT, sim, reqs, ["t_simulate", "t_worst_case"], obj, "Textbook 3-op-amp in-amp, G = (1+2R1/Rg).", write)
    # ---------------- ADC driver
    sim = {**D.ADC_FIX, "e_series": "E24"}
    sp, st, _ = measure("adc-driver-v1", D.ADC_DUT, sim, [R("R0", "p", "is_valid", "==", 1)], ["t_simulate"])
    v = vals(st); print({k: round(x, 3) for k, x in v.items() if k.startswith("adc")})
    mx = round(v["adc:max_err_lsb"] + 1.0, 1)
    reqs = [R("R1", f"sampled code error <= {mx} LSB (12-bit, 3.3 V) over 1 kHz, 2.8 V pp input", "adc:max_err_lsb", "<=", mx)]
    obj = ("Design the driver for a 12-bit SAR ADC input (fixture: MCP3201-like ADC input stage, 12 pF sample capacitor through 1 kohm, 1 us acquisition at 100 ksps, 3.3 V VDD/VREF; "
           "behavioral macro-model; DOUT is the quantized sampled code as an analog voltage). The source SIG is 1.65 V +/-1.4 V at 1 kHz; drive ADCIN from SIG with a single-supply rail-to-rail "
           f"op-amp (Simulation_SPICE:OPAMP value MCP6002, 3.3 V from VDD) and a charge-reservoir RC. The sampled code must follow SIG within {mx} LSB. No part may exceed its rating "
           "(ADC input must stay within VDD+0.3 V / VSS-0.3 V). Standard E24 values only.")
    finish("adc-driver-v1", D.ADC_DUT, sim, reqs, ["t_simulate"], obj, "Op-amp follower with RC charge reservoir (C >> Csample), per ADC datasheet driver guidance.", write)


main("--write" in sys.argv)
