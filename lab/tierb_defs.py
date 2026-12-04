"""Tier-B electronics references (textbook designs from standard formulas, verified in simulation) + fixtures."""
P = lambda ref, lib, value="": {"ref": ref, "lib": lib, "value": value}
R_, C_, D_ = "Device:R", "Device:C", "Device:D"
Q_ = "Transistor_BJT:Q_NPN_EBC"
V_ = "Simulation_SPICE:VDC"; VS_ = "Simulation_SPICE:VSIN"

# --- common-emitter amplifier: 12 V rail, 10 k source resistance, gain measured from the SOURCE (includes input loading) ---
CE_DUT = {"parts": [P("R1", R_, "47k"), P("R2", R_, "10k"), P("RC", R_, "4.7k"), P("RE1", R_, "470"), P("RE2", R_, "750"),
                    P("CIN", C_, "10u"), P("COUT", C_, "10u"), P("CE", C_, "100u"), P("Q1", Q_, "")],
          "nets": {"VP": ["R1.1", "RC.1"], "B": ["R1.2", "R2.1", "CIN.2", "Q1.2"], "GND": ["R2.2", "CE.2"],
                   "C": ["RC.2", "Q1.3", "COUT.1"], "E": ["Q1.1", "RE1.1", "RE2.1"], "E2": ["RE1.2"], "IN": ["CIN.1"], "OUT": ["COUT.2"]}}
CE_DUT["nets"]["E"] = ["Q1.1", "RE1.1"]; CE_DUT["nets"]["E2"] = ["RE1.2", "RE2.1", "CE.1"]; CE_DUT["nets"]["GND"] = ["R2.2", "CE.2", "RE2.2"]
CE_FIX = {"fixture": {"parts": [P("VCC", V_, "12"), P("VS", V_, "AC 1"), P("RS", R_, "10k"), P("RL", R_, "100k")],
                      "nets": {"VP": ["VCC.1"], "GND": ["VCC.2", "VS.2", "RL.2"], "SRC": ["VS.1", "RS.1"], "IN": ["RS.2"], "OUT": ["RL.1"]},
                      "power_flags": ["VP", "GND", "SRC"]},
          "analysis": [".ac dec 50 10 1meg"],
          "probes": {"ac": ["OUT"], "ac_in": "SRC", "gains_at_hz": [1000], "op_voltages": ["C", "E"]}}

# --- full-wave bridge rectifier + reservoir capacitor into a 120 ohm load, 12 V peak / 50 Hz ---
RECT_DUT = {"parts": [P("D1", D_, ""), P("D2", D_, ""), P("D3", D_, ""), P("D4", D_, ""), P("C1", C_, "3.3m")],
            "nets": {"ACP": ["D1.2", "D3.1"], "ACN": ["D2.2", "D4.1"], "OUT": ["D1.1", "D2.1", "C1.1"], "GND": ["D3.2", "D4.2", "C1.2"]}}
RECT_FIX = {"fixture": {"parts": [P("VAC", VS_, "SIN(0 12 50)"), P("RLOAD", R_, "120")],
                        "nets": {"ACP": ["VAC.1"], "ACN": ["VAC.2"], "OUT": ["RLOAD.1"], "GND": ["RLOAD.2"]}, "power_flags": ["GND"]},
            "analysis": [".tran 50u 300m"], "probes": {"tran": {"nodes": ["OUT"], "window": [0.2, 0.3]}}}

# --- 50 Hz twin-T notch from E24 parts (R/2 and 2C built from parallel pairs) ---
NOTCH_DUT = {"parts": [P("R1", R_, "16k"), P("R2", R_, "16k"), P("R3A", R_, "16k"), P("R3B", R_, "16k"),
                       P("C1", C_, "200n"), P("C2", C_, "200n"), P("C3A", C_, "200n"), P("C3B", C_, "200n")],
             "nets": {"IN": ["R1.1", "C1.1"], "A": ["R1.2", "R2.1", "C3A.1", "C3B.1"], "OUT": ["R2.2", "C2.2", "R2.2"][:2] + [],
                      "B": ["C1.2", "C2.1", "R3A.1", "R3B.1"], "GND": ["C3A.2", "C3B.2", "R3A.2", "R3B.2"]}}
NOTCH_DUT["nets"]["OUT"] = ["R2.2", "C2.2"]
NOTCH_FIX = {"fixture": {"parts": [P("VS", V_, "AC 1"), P("RL", R_, "10Meg")],
                         "nets": {"IN": ["VS.1"], "GND": ["VS.2", "RL.2"], "OUT": ["RL.1"]}, "power_flags": ["GND", "IN"]},
             "analysis": [".ac dec 200 10 1k"], "probes": {"ac": ["OUT"], "ac_in": "IN", "ac_windows": [[49, 51]]}}
