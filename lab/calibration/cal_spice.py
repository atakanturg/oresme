"""(4) SPICE-level checks vs datasheet application-circuit formulas, run through the harness's own netlist builder + ngspice.
CAUTION: the IC models are behavioural macro-models built FROM datasheet-typical numbers, so agreement with the datasheet formula
shows the macro-model reproduces its own inputs; it does NOT show a real part behaves that way (tolerances, parasitics, stability)."""
from _common import row
import math
import tempfile
from pathlib import Path
import numpy as np
from oresme.tools.circuit import Circuit, spice_netlist
from oresme.tools.spice import run_spice_vectors, run_exprs, ac_metrics

P = lambda ref, lib, value="", **k: {"ref": ref, "lib": lib, "value": value, **k}
R_, C_, CP_, V_, I_ = "Device:R", "Device:C", "Device:C_Polarized", "Simulation_SPICE:VDC", "Simulation_SPICE:IDC"
TI317 = "TI LM317 datasheet formula Vout=Vref(1+R2/R1)+Iadj*R2, Iadj 50 uA typ https://html.alldatasheet.com/html-pdf/95604/TI/LM317KTER/107/4/LM317KTER.html"


def _net(parts, nets, analysis):
    return spice_netlist(Circuit.from_json({"parts": parts, "nets": nets}), analysis)


def rows():
    o = []
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        # LM317: R1=240, R2=720, Vin 12, 50 ohm load
        parts = [P("U1", "Regulator_Linear:LM317_TO-220"), P("VIN", V_, "12"), P("R1", R_, "240"), P("R2", R_, "720"), P("RL", R_, "50")]
        nets = {"VIN": ["U1.3", "VIN.1"], "OUT": ["U1.2", "R1.1", "RL.1"], "ADJ": ["U1.1", "R1.2", "R2.1"], "GND": ["VIN.2", "R2.2", "RL.2"]}
        _, v = run_exprs(_net(parts, nets, [".op"]), ["v(out)"], d / "lm317")
        o.append(row("SPICE", "LM317 Vout, 240/720 ohm", v["v(out)"][0], 1.25 * (1 + 720 / 240) + 50e-6 * 720, TI317, "V", 0.01, "low"))
        o.append(dict(area="SPICE", item="LM317 Vref tolerance 1.2-1.3 V (+-4%) => Vout 4.8-5.2 V (+-0.2 V)", tool=float("nan"), ref=float("nan"), unit="V", err_pct=float("nan"), verdict="UNVERIFIED",
                      source="TI datasheet Vref min/max not extracted in my search; the .op model uses exactly 1.25 V, so a single run hides +-4%; use worst_case/monte_carlo tools", note=""))
        # 555 astable
        parts = [P("U1", "Timer:NE555P"), P("R1", R_, "1k"), P("R2", R_, "10k"), P("C1", C_, "100n"), P("C2", C_, "10n"), P("VCC", V_, "5")]
        nets = {"VCC": ["U1.8", "U1.4", "R1.1", "VCC.1"], "DIS": ["U1.7", "R1.2", "R2.1"], "TH": ["U1.6", "U1.2", "R2.2", "C1.1"], "GND": ["U1.1", "C1.2", "C2.2", "VCC.2"], "OUT": ["U1.3"], "CT": ["U1.5", "C2.1"]}
        t, vv = run_spice_vectors(_net(parts, nets, [".tran 1u 10m"]), ["OUT"], d / "555")
        out = vv["OUT"]
        edges = t[1:][(out[1:] > 2.5) & (out[:-1] <= 2.5)]
        f = 1 / np.mean(np.diff(edges[1:]))
        o.append(row("SPICE", "555 astable f = 1.44/((R1+2R2)C)", f, 1.44 / (21e3 * 100e-9), "textbook (ln2 derivation); datasheet initial accuracy ~1.5% typ / 2.25% max (ST/Fairchild) https://www.alldatasheet.jp/datasheet-pdf/pdf/447534/TGS/NE555D.html", "Hz", 0.03, "high",
                     "real parts also drift with VCC, temperature, capacitor tolerance (5-20% electrolytics/ceramics); not in a single run"))
        # RC low-pass
        net = "RC\nV1 in 0 dc 0 ac 1\nR1 in out 10k\nC1 out 0 15.915n\n.ac dec 200 10 1meg\n"
        f_, vc = run_spice_vectors(net, ["out"], d / "rc")
        mag = np.abs(vc["out"])
        fc = float(np.interp(1 / math.sqrt(2), mag[::-1], f_[::-1]))
        o.append(row("SPICE", "RC low-pass -3 dB (10k, 15.915 nF)", fc, 1 / (2 * math.pi * 10e3 * 15.915e-9), "closed form", "Hz", 0.01))
        # op-amp non-inverting gain 11: f3db = GBW/11
        for val, gbw, src in (("LM358", 1.0e6, "LM358 GBW 1 MHz typ (ON Semi; TI quotes different, vendor-dependent; recalled, not web-verified)"), ("TL072", 3.0e6, "TL072 GBW 3 MHz typ (TI/ST; recalled, not web-verified)")):
            parts = [P("U1", "Simulation_SPICE:OPAMP", val), P("RF", R_, "10k"), P("RG", R_, "1k"), P("VP", V_, "12"), P("VS", V_, "DC 0.4 AC 1")]
            nets = {"VP": ["U1.3", "VP.1"], "GND": ["U1.4", "RG.2", "VP.2", "VS.2"], "IN": ["U1.1", "VS.1"], "FB": ["U1.2", "RF.2", "RG.1"], "OUT": ["U1.5", "RF.1"]}
            f_, h = run_spice_vectors(_net(parts, nets, [".ac dec 20 100 100meg"]), ["OUT"], d / val)
            o.append(row("SPICE", f"{val} gain-11 closed-loop f-3dB = GBW/11", ac_metrics(f_, h["OUT"])["f3db_hz"], gbw / 11, src, "Hz", 0.10))
        # buck inductor ripple (LM2596 style macro-model, 12 V -> ~5 V, 33 uH, 150 kHz)
        parts = [P("U1", "Regulator_Switching:LM2596S-ADJ"), P("VIN", V_, "12"), P("L1", "Device:L_Iron", "33u"), P("D1", "Device:D_Schottky", "1N5819"),
                 P("CO", CP_, "220u"), P("R1", R_, "3.74k"), P("R2", R_, "1.2k"), P("RL", R_, "5")]
        nets = {"VIN": ["U1.1", "VIN.1", "U1.5"], "GND": ["U1.3", "VIN.2", "D1.2", "CO.2", "R2.2", "RL.2"], "SW": ["U1.2", "L1.1", "D1.1"],
                "VOUT": ["L1.2", "CO.1", "R1.1", "RL.1"], "FB": ["U1.4", "R1.2", "R2.1"]}
        try:
            t, vv = run_spice_vectors(_net(parts, nets, [".tran 0.05u 4m"]), ["VOUT", "i(L_L1)"], d / "buck", timeout=240)
            sel = t > 3.6e-3
            vout = float(vv["VOUT"][sel].mean())
            il = vv["i(L_L1)"][sel]
            ripple = float(il.max() - il.min())
            ideal = vout * (1 - vout / 12) / (33e-6 * 150e3)     # dI = Vout (1-D)/(L f), D = Vout/Vin (ideal)
            o.append(row("SPICE", "buck Vout = Vref(1+R1/R2) (1.23 V ref)", vout, 1.23 * (1 + 3.74 / 1.2), "LM2596-ADJ datasheet formula Vout=Vref(1+R2/R1) https://www.ti.com/document-viewer/LM2596/datasheet", "V", 0.05, "low"))
            o.append(row("SPICE", "buck inductor ripple dI = Vout(1-D)/(L f)", ripple, ideal, "textbook CCM buck; TI LM2596 33 uH / 12 V->5 V design point https://www.ti.com/document-viewer/LM2596/datasheet", "A", 0.15, "low",
                         f"Vout={vout:.2f} V; real inductor tolerance +-20% and saturation (Isat) alter ripple; model uses ind_params table"))
        except Exception as e:
            o.append(dict(area="SPICE", item="buck ripple", tool=float("nan"), ref=float("nan"), unit="A", err_pct=float("nan"), verdict="UNVERIFIED", source=f"simulation failed: {str(e)[:100]}", note=""))
    return o


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['item']:60s} tool={x['tool']:.5g} ref={x['ref']:.5g} err={x['err_pct']:+.2f}%")
