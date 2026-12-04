"""Chip-level electronics references (datasheet-formula designs on catalogue macro-model parts) + harness-owned fixtures.
IC models are behavioral macro-models from datasheet-typical numbers (assumed); see src/oresme/tools/parts.py."""
P = lambda ref, lib, value="", **k: {"ref": ref, "lib": lib, "value": value, **k}
R_, C_, CP_, V_, I_ = "Device:R", "Device:C", "Device:C_Polarized", "Simulation_SPICE:VDC", "Simulation_SPICE:IDC"
OA_ = "Simulation_SPICE:OPAMP"

# ---- 5 V -> 3.3 V buck (LM2596-like, 150 kHz), Vout = 1.23 V * (1 + 1.7k/1k) = 3.32 V
BUCK_DUT = {"parts": [P("U1", "Regulator_Switching:LM2596S-ADJ"), P("L1", "Device:L_Iron", "33u"), P("D1", "Device:D_Schottky", "1N5819"),
                      P("CO", CP_, "220u", vr=16), P("CI", CP_, "100u", vr=16), P("RFB1", R_, "2k"), P("RFB2", R_, "1.2k")],
            "nets": {"VIN": ["U1.1", "U1.5", "CI.1"], "GND": ["U1.3", "D1.2", "CO.2", "CI.2", "RFB2.2"], "SW": ["U1.2", "L1.1", "D1.1"],
                     "VOUT": ["L1.2", "CO.1", "RFB1.1"], "FB": ["U1.4", "RFB1.2", "RFB2.1"]},
            "power_flags": []}
BUCK_FIX = {"fixture": {"parts": [P("VIN", V_, "5"), P("VISNS", V_, "0"), P("ILOAD", I_, "PULSE(0.3 0.5 3m 2u 2u 10m)")],
                        "nets": {"VIN": ["VIN.1"], "GND": ["VIN.2", "ILOAD.2"], "VOUT": ["VISNS.1"], "LOADN": ["VISNS.2", "ILOAD.1"]},
                        "power_flags": ["VIN", "GND", "VOUT", "LOADN"]},
            "analysis": [".tran 0.1u 4.2m"],
            "probes": {"pwr": {"vin_src": "VIN", "out": "VOUT", "load_src": "VISNS", "window": [2.0e-3, 2.9e-3],
                               "step": {"t": 3e-3, "end": 4.2e-3, "band_pct": 0.5}, "startup": [2.0e-3, 2.9e-3]}},
            "net_currents": {"VIN": 1.0, "SW": 1.0, "VOUT": 0.5}}

# ---- AMS1117-3.3 LDO from a 5 V rail with a pi filter (LC) ahead of it, 0-500 mA load
LDO_DUT = {"parts": [P("U1", "Regulator_Linear:AMS1117-3.3"), P("CIN", CP_, "100u", vr=16), P("COUT", CP_, "22u", vr=16),
                     P("LF", "Device:L_Iron", "10u"), P("CF", CP_, "47u", vr=16), P("CD", C_, "100n")],
           "nets": {"VRAW": ["LF.1"], "VF": ["LF.2", "CF.1", "CIN.1", "U1.3"], "VOUT": ["U1.2", "COUT.1", "CD.1"],
                    "GND": ["U1.1", "CF.2", "CIN.2", "COUT.2", "CD.2"]}, "power_flags": ["VF"]}
LDO_FIX = {"fixture": {"parts": [P("VIN", V_, "SIN(5 0.3 100k)"), P("VISNS", V_, "0"), P("ILOAD", I_, "PULSE(0.05 0.5 1m 2u 2u 10m)")],
                       "nets": {"VRAW": ["VIN.1"], "GND": ["VIN.2", "ILOAD.2"], "VOUT": ["VISNS.1"], "LOADN": ["VISNS.2", "ILOAD.1"]},
                       "power_flags": ["VRAW", "GND", "LOADN"]},
           "analysis": [".tran 1u 2.2m"],
           "probes": {"pwr": {"vin_src": "VIN", "out": "VOUT", "load_src": "VISNS", "window": [0.6e-3, 0.95e-3],
                              "step": {"t": 1e-3, "end": 2.2e-3, "band_pct": 1.0}, "startup": [0.6e-3, 0.95e-3]},
                     "sweep": {"src": "ILOAD", "start": 0, "stop": 0.5, "step": 0.05, "out": "VOUT", "nominal": 3.3}},
           "net_currents": {"VRAW": 0.6, "VOUT": 0.5}}

# ---- 3-op-amp instrumentation amplifier, gain 1 + 2*10k/2.2k = 10.09 (20.08 dB), +/-12 V, TL072 macro-models, 0.1 % resistors
INAMP_DUT = {"parts": [P("U1", OA_, "TL072"), P("U2", OA_, "TL072"), P("U3", OA_, "TL072"), P("R1A", R_, "10k"), P("R1B", R_, "10k"), P("RG", R_, "2.2k"),
                       P("R2A", R_, "10k"), P("R2B", R_, "10k"), P("R3A", R_, "10k"), P("R3B", R_, "10k"),
                       P("CA", C_, "100n"), P("CB", C_, "100n")],
             "nets": {"INP": ["U1.1"], "INN": ["U2.1"], "N1": ["U1.2", "R1A.2", "RG.1"], "N2": ["U2.2", "R1B.1", "RG.2"], "O1": ["U1.5", "R1A.1", "R2A.1"],
                      "O2": ["U2.5", "R1B.2", "R2B.1"], "M": ["U3.2", "R2A.2", "R3A.1"], "PP": ["U3.1", "R2B.2", "R3B.1"], "OUT": ["U3.5", "R3A.2"],
                      "GND": ["R3B.2"], "VCC": ["U1.3", "U2.3", "U3.3", "CA.1"], "VEE": ["U1.4", "U2.4", "U3.4", "CB.1"]},
             "power_flags": []}
INAMP_DUT["nets"]["GND"] += ["CA.2", "CB.2"]
_inamp_common = {"parts": [P("VCC", V_, "12"), P("VEEP", V_, "12"), P("RL", R_, "10k")],
                 "nets": {"VCC": ["VCC.1"], "GND": ["VCC.2", "VEEP.1", "RL.2"], "VEE": ["VEEP.2"], "OUT": ["RL.1"]}}
def _inamp_fx(a, b):
    return {"parts": _inamp_common["parts"] + [P("VP", V_, a), P("VN", V_, b)],
            "nets": {**_inamp_common["nets"], "GND": _inamp_common["nets"]["GND"] + ["VP.2", "VN.2"], "INP": ["VP.1"], "INN": ["VN.1"]},
            "power_flags": ["VCC", "VEE", "GND", "INP", "INN"]}
INAMP_FIX = {"fixture": _inamp_fx("DC 0 AC 0.5", "DC 0 AC 0.5 180"), "analysis": [".ac dec 20 10 100k"],
             "probes": {"ac": ["OUT"], "gains_at_hz": [1000]},
             "variants": {"cm": {"fixture": _inamp_fx("DC 0 AC 1", "DC 0 AC 1")}},
             "derived": [{"name": "cmrr_db", "a": "ac:OUT:gain_db@1000", "b": "cm:ac:OUT:gain_db@1000"}], "wc_n": 40}

# ---- 12-bit SAR ADC input driver: MCP6002-like rail-to-rail follower + RC (47 ohm / 2.2 nF) into an MCP3201-like input (12 pF through 1 k, 1 us acquisition)
ADC_DUT = {"parts": [P("U1", OA_, "MCP6002"), P("RF", R_, "47"), P("CF", C_, "2.2n"), P("CD", C_, "100n")],
           "nets": {"SIG": ["U1.1"], "VDD": ["U1.3", "CD.1"], "GND": ["U1.4", "CF.2", "CD.2"], "BUF": ["U1.2", "U1.5", "RF.1"], "ADCIN": ["RF.2", "CF.1"]},
           "power_flags": []}
ADC_FIX = {"fixture": {"parts": [P("VDDS", V_, "3.3"), P("VS", V_, "SIN(1.65 1.4 1k)"), P("UADC", "Analog_ADC:MCP3201"), P("CDA", C_, "100n"), P("RDO", R_, "1Meg")],
                       "nets": {"VDD": ["VDDS.1", "UADC.8", "UADC.1", "CDA.1"], "GND": ["VDDS.2", "VS.2", "UADC.3", "UADC.4", "CDA.2", "RDO.2"], "SIG": ["VS.1"],
                                "ADCIN": ["UADC.2"], "DOUT": ["UADC.6", "RDO.1"]},
                       "power_flags": ["VDD", "GND", "SIG"], "no_connect": ["UADC.5", "UADC.7"]},
           "analysis": [".tran 20n 0.5m 0 20n"],
           "probes": {"adc": {"out": "DOUT", "src": "SIG", "fs": 100e3, "tacq": 1e-6, "vref": 3.3, "bits": 12, "window": [0.1e-3, 0.5e-3]}}}
