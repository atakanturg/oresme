"""Parts catalogue: real KiCad library symbols + SPICE models + footprints + datasheet-level ratings, and the ratings check.

EVIDENCE LABELS. Discrete devices use textbook SPICE models. Every IC (op-amp, comparator, LDO, 78xx, LM317, 555, buck/boost,
logic, ADC, DAC, H-bridge) is a BEHAVIORAL MACRO-MODEL FROM DATASHEET-TYPICAL NUMBERS (ASSUMED): it is not the vendor model, it
reproduces the headline numbers only (GBW, slew, Vos, Ib, swing, dropout, Iq, ...). Ratings are datasheet absolute-maximum / typical
limits typed in here by the harness (assumed, not read from a datasheet at run time). The ratings check only knows the simulated
operating point; it is not a thermal or reliability certification."""
from __future__ import annotations

import math
import re

from .eseries import parse_value

ASSUMED = "behavioral macro-model from datasheet-typical numbers (assumed)"
_PI2 = 2 * math.pi
SOT23, SOT23_5, SOT23_6 = "Package_TO_SOT_SMD:SOT-23", "Package_TO_SOT_SMD:SOT-23-5", "Package_TO_SOT_SMD:SOT-23-6"
TO220, TO92 = "Package_TO_SOT_THT:TO-220-3_Vertical", "Package_TO_SOT_THT:TO-92_Inline"
SOIC8, DIP8 = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "Package_DIP:DIP-8_W7.62mm"
PH = "Connector_PinHeader_2.54mm:PinHeader_1x%02d_P2.54mm_Vertical"

# lib -> kind, roles (role -> schematic pin number), footprints (smd/tht), padmap (schematic pin -> pad), ic (needs decoupling)
PARTS: dict[str, dict] = {
    "Device:C_Polarized": dict(kind="cap_pol", roles={"p": "1", "n": "2"}, fp="Capacitor_SMD:CP_Elec_6.3x5.4", tht="Capacitor_THT:CP_Radial_D6.3mm_P2.50mm"),
    "Device:L_Iron": dict(kind="ind_pwr", roles={"a": "1", "b": "2"}, fp="Inductor_SMD:L_12x12mm_H8mm", tht="Inductor_THT:L_Radial_D8.7mm_P5.00mm_Fastron_07HCP"),
    "Device:D_Schottky": dict(kind="diode", roles={"k": "1", "a": "2"}, fp="Diode_SMD:D_SMA", tht="Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"),
    "Device:D_Zener": dict(kind="zener", roles={"k": "1", "a": "2"}, fp="Diode_SMD:D_SOD-123", tht="Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal"),
    "Device:R_Potentiometer": dict(kind="pot", roles={"a": "1", "w": "2", "b": "3"}, fp="Potentiometer_THT:Potentiometer_Bourns_3386P_Vertical"),
    "Device:Crystal": dict(kind="xtal", roles={"a": "1", "b": "2"}, fp="Crystal:Crystal_SMD_HC49-SD", tht="Crystal:Crystal_HC49-4H_Vertical"),
    "Device:Transformer_1P_1S": dict(kind="xfmr", roles={"pa": "1", "pb": "2", "sa": "3", "sb": "4"}, fp="Transformer_THT:Transformer_Breve_TEZ-22x24",
                                     padmap={"1": "1", "2": "2", "3": "5", "4": "6"}),
    "Switch:SW_SPST": dict(kind="switch", roles={"a": "1", "b": "2"}, fp="Button_Switch_THT:SW_PUSH_6mm"),
    "Switch:SW_Push": dict(kind="switch", roles={"a": "1", "b": "2"}, fp="Button_Switch_THT:SW_PUSH_6mm"),
    "Relay:Relay_SPDT": dict(kind="relay", roles={"com": "11", "nc": "12", "no": "14", "c1": "A1", "c2": "A2"}, fp="Relay_THT:Relay_SPDT_SANYOU_SRD_Series_Form_C",
                             padmap={"A1": "1", "A2": "2", "11": "3", "12": "4", "14": "5"}),   # SRD-05VDC pad order (assumed)
    "Transistor_FET:2N7002": dict(kind="nmos", roles={"g": "1", "s": "2", "d": "3"}, fp=SOT23, tht=SOT23),
    "Transistor_FET:IRLZ44N": dict(kind="nmos", roles={"g": "1", "d": "2", "s": "3"}, fp=TO220, tht=TO220),
    "Transistor_FET:BS250": dict(kind="pmos", roles={"d": "1", "g": "2", "s": "3"}, fp=TO92, tht=TO92),
    "Transistor_FET:IRF9540N": dict(kind="pmos", roles={"g": "1", "d": "2", "s": "3"}, fp=TO220, tht=TO220),
    "Device:Q_NJFET_DGS": dict(kind="jfet", roles={"d": "1", "g": "2", "s": "3"}, fp=TO92, tht=TO92),
    "Timer:NE555P": dict(kind="ne555", roles={"gnd": "1", "trig": "2", "out": "3", "rst": "4", "cont": "5", "thr": "6", "dis": "7", "vcc": "8"},
                         fp=SOIC8, tht=DIP8, ic=True),
    "Regulator_Linear:L7805": dict(kind="reg", roles={"in": "1", "gnd": "2", "out": "3"}, fp=TO220, tht=TO220, ic=True),
    "Regulator_Linear:LM317_TO-220": dict(kind="reg", roles={"adj": "1", "out": "2", "in": "3"}, fp=TO220, tht=TO220, ic=True),
    "Regulator_Linear:AMS1117-3.3": dict(kind="reg", roles={"gnd": "1", "out": "2", "in": "3"}, fp="Package_TO_SOT_SMD:SOT-223-3_TabPin2", tht=TO220, ic=True),
    "Regulator_Linear:MIC5219-3.3YM5": dict(kind="reg", roles={"in": "1", "gnd": "2", "en": "3", "out": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "Regulator_Linear:LP2985-3.3": dict(kind="reg", roles={"in": "1", "gnd": "2", "en": "3", "out": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "Regulator_Switching:LM2596S-ADJ": dict(kind="buck", roles={"in": "1", "sw": "2", "gnd": "3", "fb": "4", "en": "5"},
                                            fp="Package_TO_SOT_SMD:TO-263-5_TabPin3", tht="Package_TO_SOT_THT:TO-220-5_P3.4x3.7mm_StaggerOdd_Lead3.8mm_Vertical", ic=True),
    "Regulator_Switching:MT3608": dict(kind="boost", roles={"sw": "1", "gnd": "2", "fb": "3", "en": "4", "in": "5"}, fp=SOT23_6, tht=SOT23_6, ic=True),
    "74xGxx:74LVC1G08": dict(kind="gate", gate="and", roles={"a": "1", "b": "2", "gnd": "3", "y": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "74xGxx:74LVC1G00": dict(kind="gate", gate="nand", roles={"a": "1", "b": "2", "gnd": "3", "y": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "74xGxx:74LVC1G32": dict(kind="gate", gate="or", roles={"a": "1", "b": "2", "gnd": "3", "y": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "74xGxx:74LVC1G86": dict(kind="gate", gate="xor", roles={"a": "1", "b": "2", "gnd": "3", "y": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "74xGxx:74LVC1G04": dict(kind="gate", gate="not", roles={"a": "2", "gnd": "3", "y": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "74xGxx:74LVC1G79": dict(kind="dff", roles={"d": "1", "clk": "2", "gnd": "3", "q": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "Analog_ADC:MCP3201": dict(kind="adc", roles={"vref": "1", "inp": "2", "inn": "3", "vss": "4", "cs": "5", "dout": "6", "clk": "7", "vdd": "8"},
                               fp=SOIC8, tht=DIP8, ic=True),
    "Analog_DAC:MCP4725xxx-xCH": dict(kind="dac", roles={"out": "1", "vss": "2", "vdd": "3", "sda": "4", "scl": "5", "a0": "6"}, fp=SOT23_6, tht=SOT23_6, ic=True),
    "Driver_Motor:DRV8871DDA": dict(kind="hbridge", roles={"gnd": "1", "in2": "2", "in1": "3", "ilim": "4", "vm": "5", "out1": "6", "out2": "8"},
                                    fp="Package_SO:HSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.1mm", tht="Package_SO:HSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.1mm",
                                    ic=True, padmap={"7": "1", "9": "1"}),
    "Connector:Barrel_Jack": dict(kind="conn", roles={"tip": "1", "sleeve": "2"}, fp="Connector_BarrelJack:BarrelJack_Horizontal"),
    "Connector:USB_C_Receptacle_PowerOnly_6P": dict(kind="conn", roles={"cc1": "A5", "vbus": "A9", "gnd": "A12", "cc2": "B5", "vbus2": "B9", "gnd2": "B12", "shield": "SH"},
                                                    fp="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12"),
    "Connector_Generic:Conn_02x20_Odd_Even": dict(kind="mcu", roles={}, fp="Connector_PinHeader_2.54mm:PinHeader_2x20_P2.54mm_Vertical", ic=True),
}
for _n in (2, 3, 4, 6):
    PARTS[f"Connector_Generic:Conn_01x{_n:02d}"] = dict(kind="conn", roles={f"p{i}": str(i) for i in range(1, _n + 1)}, fp=PH % _n)
PARTS["Simulation_SPICE:OPAMP"] = dict(kind="opamp", roles={"inp": "1", "inn": "2", "vcc": "3", "vee": "4", "out": "5"},
                                        fp=SOIC8, tht=DIP8, padmap={"1": "3", "2": "2", "3": "7", "4": "4", "5": "6"}, ic=True, builtin=True)
EXTRA_LIBS = set(PARTS) - {"Simulation_SPICE:OPAMP"}
KIND_CLASS = {"cap_pol": "cap", "ind_pwr": "ind", "diode": "diode", "zener": "diode", "led": "diode", "nmos": "fet", "pmos": "fet", "jfet": "fet",
              "reg": "reg", "buck": "reg", "boost": "reg", "ne555": "ic", "opamp": "ic", "gate": "ic", "dff": "ic", "adc": "ic", "dac": "ic",
              "hbridge": "ic", "relay": "ic", "pot": "ic"}
IC_KINDS = {"reg", "buck", "boost", "ne555", "opamp", "gate", "dff", "adc", "dac", "hbridge"}
RATE_KINDS = ("res", "cap", "ind", "diode", "bjt", "fet", "reg", "ic")


def part_kind(p: dict) -> str | None:
    lib = p["lib"]
    return (PARTS.get(lib) or {}).get("kind") or {"Device:R": "res", "Device:C": "cap", "Device:L": "ind", "Device:D": "diode", "Device:LED": "diode",
                                                  "Transistor_BJT:Q_NPN_EBC": "bjt", "Transistor_BJT:Q_PNP_EBC": "bjt"}.get(lib)


# ---------------------------------------------------------------- variants (datasheet-typical, assumed)
OPAMPS = {   # gbw Hz, sr V/s, vos V, ib A, hi/lo = output headroom to V+/V- (V), rout, iq A, en V/rtHz, cmrr ratio, a0, vmax V, iout A
    "LM358": dict(a0=1e5, gbw=1e6, sr=0.3e6, vos=2e-3, ib=45e-9, hi=1.5, lo=0.05, rout=100, iq=0.5e-3, en=40e-9, cmrr=17800, vmax=32, iout=0.02, tc=7e-6, p2=3.0),
    "TL072": dict(a0=2e5, gbw=3e6, sr=13e6, vos=3e-3, ib=65e-12, hi=1.5, lo=1.5, rout=80, iq=1.4e-3, en=18e-9, cmrr=1e5, vmax=36, iout=0.01, tc=10e-6, p2=3.0),
    "MCP6002": dict(a0=1e5, gbw=1e6, sr=0.6e6, vos=0.5e-3, ib=1e-12, hi=0.025, lo=0.025, rout=100, iq=0.1e-3, en=28e-9, cmrr=6300, vmax=6.0, iout=0.0225, tc=2e-6, p2=3.0),
}
COMPARATORS = {"LM393": dict(oc=True, tpd=1.3e-6, vos=2e-3, ib=25e-9, hi=0.0, lo=0.25, ron=60.0, iq=0.4e-3, vmax=36, iout=0.02),
               "TLV3201": dict(oc=False, tpd=40e-9, vos=1e-3, ib=1e-12, hi=0.05, lo=0.05, ron=50.0, iq=0.4e-3, vmax=5.5, iout=0.03)}
# vset V (or 1.25 reference for LM317), vdo0 + rdo*I dropout, iq A, psrr dB (ripple feed-through), fbw loop bandwidth Hz, tc V/K, vin_max, i_max, theta K/W, tj_max
REGS = {
    "L7805": dict(vset=5.0, vdo0=1.8, rdo=0.2, iq=5e-3, psrr=62, fbw=2e5, tc=-1e-3 * 0.5, vinmax=35, imax=1.5, theta=50, tjmax=125),
    "L7812": dict(vset=12.0, vdo0=1.8, rdo=0.2, iq=5e-3, psrr=60, fbw=2e5, tc=-1e-3, vinmax=35, imax=1.5, theta=50, tjmax=125),
    "L7809": dict(vset=9.0, vdo0=1.8, rdo=0.2, iq=5e-3, psrr=60, fbw=2e5, tc=-1e-3, vinmax=35, imax=1.5, theta=50, tjmax=125),
    "LM317": dict(vset=1.25, vdo0=1.7, rdo=0.25, iq=50e-6, psrr=65, fbw=2e5, tc=-0.5e-3 * 0.1, vinmax=40, imax=1.5, theta=50, tjmax=125, adj=True, vio=40),
    "AMS1117-3.3": dict(vset=3.3, vdo0=0.9, rdo=0.25, iq=5e-3, psrr=60, fbw=2e5, tc=0.0, vinmax=15, imax=0.8, theta=90, tjmax=125),
    "MIC5219-3.3": dict(vset=3.3, vdo0=0.05, rdo=0.6, iq=0.15e-3, psrr=70, fbw=5e5, tc=0.0, vinmax=16, imax=0.5, theta=220, tjmax=125),
    "LP2985-3.3": dict(vset=3.3, vdo0=0.05, rdo=1.5, iq=0.12e-3, psrr=65, fbw=3e5, tc=0.0, vinmax=16, imax=0.15, theta=220, tjmax=125),
}
REG_DEFAULT = {"Regulator_Linear:L7805": "L7805", "Regulator_Linear:LM317_TO-220": "LM317", "Regulator_Linear:AMS1117-3.3": "AMS1117-3.3",
               "Regulator_Linear:MIC5219-3.3YM5": "MIC5219-3.3", "Regulator_Linear:LP2985-3.3": "LP2985-3.3"}
CONVERTERS = {   # vref FB reference, fsw, rds switch on-res, ilim rated switch current, gm/rc/cc compensation (tuned in simulation), vinmin/vinmax, theta
    "LM2596S-ADJ": dict(mode="buck", vref=1.23, fsw=150e3, rds=0.25, ilim=3.0, gm=1e-3, rc=15e3, cc=20e-9, vinmax=40, vinmin=4.5, theta=40, tjmax=125, vnom=12.0, iq=5e-3),
    "MT3608": dict(mode="boost", vref=0.6, fsw=1.2e6, rds=0.1, ilim=2.0, gm=0.5e-3, rc=30e3, cc=47e-9, vinmax=24, vinmin=2.0, theta=100, tjmax=125, vnom=5.0, iq=1.0e-3, vout_max=28),
}
CONV_DEFAULT = {"Regulator_Switching:LM2596S-ADJ": "LM2596S-ADJ", "Regulator_Switching:MT3608": "MT3608"}
# diodes: spice model name -> (.model text, ratings)
DIODES = {
    "1N4148": ("D(IS=2.5n N=1.75 RS=0.6 CJO=4p BV=100)", dict(i_avg=0.2, i_pk=0.45, vr=100)),
    "1N4007": ("D(IS=76n N=1.45 RS=0.034 CJO=20p BV=1000)", dict(i_avg=1.0, i_pk=30.0, vr=1000)),
    "1N5819": ("D(IS=3u N=1.05 RS=0.04 CJO=110p BV=40 EG=0.69 XTI=2)", dict(i_avg=1.0, i_pk=25.0, vr=40)),
    "SS34": ("D(IS=8u N=1.05 RS=0.025 CJO=300p BV=40 EG=0.69 XTI=2)", dict(i_avg=3.0, i_pk=80.0, vr=40)),
    "BAT54": ("D(IS=0.3u N=1.05 RS=2 CJO=7p BV=30 EG=0.69 XTI=2)", dict(i_avg=0.2, i_pk=0.6, vr=30)),
}
LEDS = {"red": (1.9, 2.0e-18, 30e-3), "green": (2.1, 1e-19, 30e-3), "yellow": (2.0, 5e-19, 30e-3), "blue": (3.0, 1e-27, 30e-3),
        "white": (3.1, 1e-28, 30e-3), "ir": (1.25, 1e-12, 50e-3)}
MOSFETS = {   # kp=5 level-1 with W chosen so Rds(on) hits the datasheet number at vgs_t; capacitances give switching loss
    "2N7002": dict(p="n", vto=1.8, rds=2.0, vgs_t=5, ciss=50e-12, crss=5e-12, vds=60, id=0.115, vgs=20, pd=0.35, theta=357, tjmax=150),
    "BSS138": dict(p="n", vto=1.3, rds=3.5, vgs_t=4.5, ciss=40e-12, crss=5e-12, vds=50, id=0.22, vgs=20, pd=0.36, theta=350, tjmax=150),
    "IRLZ44N": dict(p="n", vto=1.6, rds=0.022, vgs_t=5, ciss=1700e-12, crss=150e-12, vds=55, id=47, vgs=16, pd=2.0, theta=62, tjmax=175),
    "BS250": dict(p="p", vto=-2.0, rds=14.0, vgs_t=10, ciss=60e-12, crss=8e-12, vds=45, id=0.18, vgs=20, pd=0.7, theta=180, tjmax=150),
    "IRF9540N": dict(p="p", vto=-3.0, rds=0.117, vgs_t=10, ciss=1300e-12, crss=140e-12, vds=100, id=23, vgs=20, pd=2.0, theta=62, tjmax=175),
    "IRF4905": dict(p="p", vto=-3.0, rds=0.02, vgs_t=10, ciss=3400e-12, crss=640e-12, vds=55, id=74, vgs=20, pd=2.0, theta=62, tjmax=175),
}
MOS_DEFAULT = {"Transistor_FET:2N7002": "2N7002", "Transistor_FET:IRLZ44N": "IRLZ44N", "Transistor_FET:BS250": "BS250", "Transistor_FET:IRF9540N": "IRF9540N"}
BJTS = {   # generic default keeps the old behaviour (BF from the part); named variants add ratings and a footprint
    "": dict(ic=0.2, vce=40, pd=0.625, theta=200, tjmax=150, fp=None),
    "2N3904": dict(npn=True, ic=0.2, vce=40, pd=0.625, theta=200, tjmax=150, bf=200, fp=None),
    "2N3906": dict(npn=False, ic=0.2, vce=40, pd=0.625, theta=200, tjmax=150, bf=150, fp=None),
    "2N2222": dict(npn=True, ic=0.6, vce=40, pd=0.5, theta=250, tjmax=150, bf=150, fp=None),
    "TIP31C": dict(npn=True, ic=3.0, vce=100, pd=2.0, theta=62, tjmax=150, bf=40, fp=TO220),
    "TIP32C": dict(npn=False, ic=3.0, vce=100, pd=2.0, theta=62, tjmax=150, bf=40, fp=TO220),
}
JFET = dict(vto=-2.0, beta=1.3e-3, lam=2e-3, vgs=35, id=0.05, pd=0.35, theta=357, tjmax=150)
R_PKG = {"0603": (0.1, 75, "Resistor_SMD:R_0603_1608Metric"), "0805": (0.125, 150, "Resistor_SMD:R_0805_2012Metric"),
         "1206": (0.25, 200, "Resistor_SMD:R_1206_3216Metric"), "2512": (1.0, 200, "Resistor_SMD:R_2512_6332Metric"),
         "axial": (0.25, 250, "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal"),
         "axial_0.5W": (0.5, 350, "Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P12.70mm_Horizontal"),
         "axial_1W": (1.0, 350, "Resistor_THT:R_Axial_DIN0411_L9.9mm_D3.6mm_P12.70mm_Horizontal")}
C_VR_MAX = {"Device:C": 100.0, "Device:C_Polarized": 63.0}      # the largest rating the catalogue offers; a declared vr above it is rejected
C_VR_DEFAULT = {"Device:C": 25.0, "Device:C_Polarized": 25.0}


# ---------------------------------------------------------------- helpers on a part dict
def r_pkg(p: dict) -> tuple[float, float, str]:
    k = p.get("pkg", "0805")
    if k not in R_PKG:
        raise ValueError(f"{p['ref']}: unknown resistor package {k!r}; have {sorted(R_PKG)}")
    return R_PKG[k]


def cap_vr(p: dict) -> float:
    return float(p.get("vr", C_VR_DEFAULT.get(p["lib"], 25.0)))


def validate_part(p: dict) -> None:
    """Rejects parts whose declared variant is not in the catalogue (harness-owned tables cannot be bypassed)."""
    lib, v = p["lib"], str(p.get("value", "")).strip()
    if lib == "Device:R" and "pkg" in p:
        r_pkg(p)
    if lib in C_VR_MAX and "vr" in p and not 0 < float(p["vr"]) <= C_VR_MAX[lib]:
        raise ValueError(f"{p['ref']}: capacitor voltage rating {p['vr']} V is not offered (max {C_VR_MAX[lib]:g} V)")
    k = (PARTS.get(lib) or {}).get("kind")
    if lib == "Simulation_SPICE:OPAMP" and v and v not in OPAMPS and v not in COMPARATORS:
        raise ValueError(f"{p['ref']}: op-amp/comparator value {v!r} not in catalogue {sorted(OPAMPS) + sorted(COMPARATORS)} (empty = generic OPAMP_GEN)")
    if k in ("nmos", "pmos") and v and v not in MOSFETS:
        raise ValueError(f"{p['ref']}: MOSFET value {v!r} not in catalogue {sorted(MOSFETS)}")
    if k in ("nmos", "pmos") and v and MOSFETS[v]["p"] != ("n" if k == "nmos" else "p"):
        raise ValueError(f"{p['ref']}: {v} has the wrong channel type for {lib}")
    if k == "reg" and v and v not in REGS and not re.fullmatch(r"L78\d\d", v):
        raise ValueError(f"{p['ref']}: regulator value {v!r} not in catalogue {sorted(REGS)}")
    if lib.startswith("Transistor_BJT") and v and v not in BJTS:
        raise ValueError(f"{p['ref']}: BJT value {v!r} not in catalogue {sorted(BJTS)[1:]}")
    if lib == "Device:LED" and v and v.lower() in LEDS:
        pass
    if k in _EXT_KINDS:
        from . import parts_ext
        parts_ext.validate(p, k)
    if k == "mcu" and v not in MCU_BOARDS:
        raise ValueError(f"{p['ref']}: MCU board value must be one of {sorted(MCU_BOARDS)}")


def variant_key(p: dict) -> str:
    lib, v = p["lib"], str(p.get("value", "")).strip()
    if lib in REG_DEFAULT:
        return v or REG_DEFAULT[lib]
    if lib in MOS_DEFAULT:
        return v or MOS_DEFAULT[lib]
    if lib in CONV_DEFAULT:
        return (v.split()[0] if v else CONV_DEFAULT[lib]) if (v.split() or [""])[0] in CONVERTERS or not v else CONV_DEFAULT[lib]
    return v


def reg_params(p: dict) -> dict:
    key = variant_key(p)
    if key in REGS:
        return REGS[key]
    m = re.fullmatch(r"L78(\d\d)", key)
    return {**REGS["L7805"], "vset": float(m.group(1))}


def footprint_for_part(p: dict, tht: bool) -> str | None:
    """Catalogue footprint (None when the part is not a catalogue part)."""
    lib = p["lib"]
    if lib == "Device:R":
        if "pkg" in p:
            return r_pkg(p)[2]
        return None
    if lib.startswith("Transistor_BJT"):
        fp = BJTS.get(str(p.get("value", "")).strip(), BJTS[""])["fp"]
        return fp
    info = PARTS.get(lib)
    if not info:
        return None
    if info["kind"] in ("nmos", "pmos") and str(p.get("value", "")).strip() in MOSFETS and lib in ("Transistor_FET:2N7002",) and p.get("value") == "IRLZ44N":
        return TO220
    if info["kind"] == "ind_pwr" and not tht:
        return inductor_footprint(p)
    return info.get("tht", info["fp"]) if tht else info["fp"]


# shielded SMD power inductors with a KiCad 3D model: (max current A, footprint). Sized by the rated/saturation current.
INDUCTOR_SMD = [(3.5, "Inductor_SMD:L_Bourns_SRP5030T"), (6.0, "Inductor_SMD:L_Bourns_SRP6060FA"), (1e9, "Inductor_SMD:L_Bourns_SRP1050WA")]


def inductor_footprint(p: dict) -> str:
    """Compact shielded power inductor footprint (with 3D body) chosen by current: part keys i/isat/current (A), else the catalogue Isat of its value."""
    cur = next((float(p[k]) for k in ("isat", "current", "i") if p.get(k) not in (None, "") and str(p[k]).replace(".", "", 1).isdigit()), None)
    if cur is None:
        try:
            cur = ind_params(parse_value(str(p.get("value", ""))))[1]
        except Exception:
            cur = 3.0
    return next(fp for lim, fp in INDUCTOR_SMD if cur <= lim)


# ---------------------------------------------------------------- MCU boards (pin function tables, no firmware simulation)
def _pico() -> dict:
    gp = {1: 0, 2: 1, 4: 2, 5: 3, 6: 4, 7: 5, 9: 6, 10: 7, 11: 8, 12: 9, 14: 10, 15: 11, 16: 12, 17: 13, 19: 14, 20: 15, 21: 16, 22: 17,
          24: 18, 25: 19, 26: 20, 27: 21, 29: 22, 31: 26, 32: 27, 34: 28}
    power = {3: "GND", 8: "GND", 13: "GND", 18: "GND", 23: "GND", 28: "GND", 33: "AGND", 38: "GND", 36: "3V3", 39: "VSYS", 40: "VBUS", 30: "RUN", 35: "ADC_VREF", 37: "3V3_EN"}
    uart = {"UART0_TX": (0, 12, 16), "UART0_RX": (1, 13, 17), "UART1_TX": (4, 8, 20), "UART1_RX": (5, 9, 21)}
    funcs: dict[str, set[str]] = {}
    for pin, g in gp.items():
        f = {f"GP{g}", "SIO", f"PWM{(g // 2) % 8}{'AB'[g % 2]}", f"I2C{(g // 2) % 2}_{'SDA' if g % 2 == 0 else 'SCL'}",
             f"SPI{(g // 8) % 2}_{('RX', 'CSN', 'SCK', 'TX')[g % 4]}"}
        f |= {k for k, v in uart.items() if g in v}
        if 26 <= g <= 28:
            f.add(f"ADC{g - 26}")
        funcs[str(pin)] = f
    return {"name": "Raspberry Pi Pico (RP2040 dev board)", "gpio": funcs, "power": {str(k): v for k, v in power.items()}, "vmax_in": 3.6,
            "note": "pin functions per the RP2040 function-select table (assumed transcription); the 40-pin header stands in for the module"}


MCU_BOARDS = {"PICO": _pico()}


def firmware_check(parts: list[dict], pin_net: dict[str, str], nets: dict[str, list[str]], assign: dict[str, str]) -> dict:
    """Pin-function conflict rules for an MCU board part. `assign` maps "U1.<pin>" -> function. -> {metric: (value, detail)}."""
    bad_func, power_use, dup, floating = [], [], [], []
    mcus = {p["ref"]: MCU_BOARDS[p["value"]] for p in parts if (PARTS.get(p["lib"]) or {}).get("kind") == "mcu"}
    if not mcus:
        return {}
    seen: dict[tuple[str, str], str] = {}
    for key, func in assign.items():
        ref, _, pin = key.partition(".")
        if ref not in mcus:
            bad_func.append(f"{key}: not an MCU pin")
            continue
        b = mcus[ref]
        if pin in b["power"]:
            power_use.append(f"{key} is {b['power'][pin]}, cannot be {func}")
        elif pin not in b["gpio"] or func not in b["gpio"][pin]:
            bad_func.append(f"{key} cannot be {func} (has {sorted(b['gpio'].get(pin, []))})")
        if (ref, func) in seen and seen[(ref, func)] != pin and func != "SIO":
            dup.append(f"{func} assigned to both pin {seen[(ref, func)]} and {pin}")
        seen[(ref, func)] = pin
    for ref, b in mcus.items():          # a connected signal pin with no declared function is unplanned firmware
        for pin in b["gpio"]:
            k = f"{ref}.{pin}"
            if k in pin_net and k not in assign:
                floating.append(f"{k} (net {pin_net[k]}) has no firmware function assigned")
    return {"fw_unavailable_functions": (float(len(bad_func) + len(power_use)), "; ".join(bad_func + power_use)),
            "fw_pin_conflicts": (float(len(dup)), "; ".join(dup)),
            "fw_unassigned_pins": (float(len(floating)), "; ".join(floating))}


def parallel_regulators(parts: list[dict], pin_net: dict, owner: dict) -> list[str]:
    """Refs of switching regulators (buck/boost) that share a feedback net or drive the same output net through their inductors.
    A part with a truthy `parallel_reason` (stated reason, e.g. current sharing with real per-phase sensing) is exempt."""
    regs = [p for p in parts if (PARTS.get(p["lib"]) or {}).get("kind") in ("buck", "boost") and not p.get("parallel_reason")]
    seen: dict[tuple, list[str]] = {}
    for p in regs:
        roles = PARTS[p["lib"]]["roles"]
        fb = pin_net.get(f"{p['ref']}.{roles.get('fb', '')}")
        if fb and fb not in ("GND", "0"):
            seen.setdefault(("fb", fb), []).append(p["ref"])
        sw = pin_net.get(f"{p['ref']}.{roles.get('sw', '')}")
        for q in parts:
            if PARTS.get(q["lib"], {}).get("kind") == "ind_pwr":
                a, b = pin_net.get(f"{q['ref']}.1"), pin_net.get(f"{q['ref']}.2")
                if sw and sw in (a, b):
                    out = b if sw == a else a
                    if out:
                        seen.setdefault(("out", out), []).append(p["ref"])
    return sorted({r for refs in seen.values() if len(set(refs)) > 1 for r in refs})


def system_checks(parts: list[dict], nets: dict[str, list[str]], output_rails: int | None = None) -> dict:
    """Netlist-level board-system rules: USB-C sink needs 5.1 k pull-downs on CC1/CC2; every IC supply pin needs a capacitor to its ground."""
    pin_net = {pr: n for n, pins in nets.items() for pr in pins}
    owner = {p["ref"]: p for p in parts}
    by_net: dict[str, list[str]] = {}
    for n, pins in nets.items():
        by_net[n] = [pr for pr in pins]
    def two_pin_to_gnd(net, libs):
        out = []
        for pr in by_net.get(net, []):
            ref, _, num = pr.partition(".")
            q = owner[ref]
            if q["lib"] in libs:
                other = f"{ref}.{'2' if num == '1' else '1'}"
                out.append((q, pin_net.get(other)))
        return out
    cc_missing, dec_missing = [], []
    for p in parts:
        info = PARTS.get(p["lib"]) or {}
        if p["lib"].startswith("Connector:USB_C"):
            for cc in ("A5", "B5"):
                net = pin_net.get(f"{p['ref']}.{cc}")
                ok = False
                if net and any((owner[q.partition(".")[0]]["lib"] in PARTS and PARTS[owner[q.partition(".")[0]]["lib"]]["kind"] == "pd") for q in by_net.get(net, [])):
                    continue      # a USB-PD sink controller (CH224K-like) provides Rd internally
                for q, other in two_pin_to_gnd(net, {"Device:R"}) if net else []:
                    try:
                        ok |= abs(parse_value(q.get("value", "0")) - 5100) <= 0.1 * 5100 and other in ("GND", "0")
                    except ValueError:
                        pass
                if not ok:
                    cc_missing.append(f"{p['ref']}.{cc}")
        if info.get("ic") and info["kind"] not in ("mcu",):
            roles = info["roles"]
            vp = pin_net.get(f"{p['ref']}.{roles.get('vcc') or roles.get('vdd') or roles.get('in') or roles.get('vm') or ''}")
            if info["kind"] == "opamp":
                continue
            if vp is None:
                continue
            ok = any(q["lib"] in ("Device:C", "Device:C_Polarized") and other in ("GND", "0") for q, other in two_pin_to_gnd(vp, {"Device:C", "Device:C_Polarized"}))
            if not ok:
                dec_missing.append(p["ref"])
    par = parallel_regulators(parts, pin_net, owner)
    if output_rails == 1:      # single-rail brief (spec.sim["output_rails"] == 1): more than one switching regulator needs a stated parallel_reason
        regs = [p["ref"] for p in parts if (PARTS.get(p["lib"]) or {}).get("kind") in ("buck", "boost") and not p.get("parallel_reason")]
        par = sorted(set(par) | (set(regs) if len(regs) > 1 else set()))
    return {"parallel_regs": (float(len(par)), "switching regulators paralleled on one rail or sharing a feedback net without a stated reason (parallel_reason): " + str(par)),
            "usbc_cc_missing": (float(len(cc_missing)), f"USB-C CC pins without 5.1k to GND: {cc_missing}"),
            "ic_decap_missing": (float(len(dec_missing)), f"IC supply pins without a capacitor to GND on the supply net: {dec_missing}")}


# ---------------------------------------------------------------- SPICE macro-models
def opamp_subckt(name: str, v: dict) -> str:
    gm_c = _PI2 * v["gbw"]                    # gm per farad of integrator C
    c1 = 1e-9
    gm = gm_c * c1
    r1 = v["a0"] / gm
    rnoise = v["en"] ** 2 / 1.656e-20          # 4kT = 1.656e-20 J at 300 K
    imax = v["sr"] * c1
    r2 = 1e3
    c2 = 1.0 / (_PI2 * r2 * v["p2"] * v["gbw"])
    return f"""* {name}: {ASSUMED}: A0={v['a0']:g} GBW={v['gbw']:g} SR={v['sr']:g} V/s Vos={v['vos']:g} Ib={v['ib']:g} swing hi/lo={v['hi']:g}/{v['lo']:g} CMRR={v['cmrr']:g} en={v['en']:g}
.subckt {name} inp inn vcc vee out
Ibp inp vee DC {v['ib']:g}
Ibn inn vee DC {v['ib']:g}
Iq vcc vee DC {v['iq']:g}
Rn inp ni {rnoise:g}
Bvos ip ni V={v['vos']:g}+{v['tc']:g}*(temper-27)+0.5*(v(inp)+v(inn))/{v['cmrr']:g}
Bg 0 n1 I={imax:g}*tanh({gm:g}*(v(ip)-v(inn))/{imax:g})
R1 n1 0 {r1:g}
C1 n1 0 {c1:g}
E2 n2i 0 n1 0 1
R2 n2i n2 {r2:g}
C2 n2 0 {c2:g}
Bt t 0 V=0.5*(v(n2)+v(vee)+{v['lo']:g}+sqrt((v(n2)-v(vee)-{v['lo']:g})*(v(n2)-v(vee)-{v['lo']:g})+1e-4))
Bo oi 0 V=0.5*(v(t)+v(vcc)-{v['hi']:g}-sqrt((v(t)-v(vcc)+{v['hi']:g})*(v(t)-v(vcc)+{v['hi']:g})+1e-4))
Ro oi out {v['rout']:g}
.ends {name}"""


def comparator_subckt(name: str, v: dict) -> str:
    rc = 1e3
    c = v["tpd"] / (0.69 * rc * 2)
    if v["oc"]:
        outstage = f"Bs out vee I=(1-v(dl))/2*(v(out)-v(vee))/{v['ron']:g}\nIleak out vee DC 1n"
    else:
        outstage = (f"Bo oi 0 V=0.5*(v(vcc)+{v['hi']:g}+v(vee)+{v['lo']:g})+0.5*(v(vcc)-{v['hi']:g}-v(vee)-{v['lo']:g})*v(dl)\n"
                    f"Ro oi out {v['ron']:g}")
    return f"""* {name}: {ASSUMED}: comparator, tpd={v['tpd']:g}, Vos={v['vos']:g}, {'open-collector' if v['oc'] else 'push-pull'}
.subckt {name} inp inn vcc vee out
Ibp inp vee DC {v['ib']:g}
Ibn inn vee DC {v['ib']:g}
Iq vcc vee DC {v['iq']:g}
Bd d 0 V=tanh((v(inp)-v(inn)-{v['vos']:g})/1m)
Rd d dl {rc:g}
Cd dl 0 {c:g}
{outstage}
.ends {name}"""


def ldo_subckt(name: str, v: dict) -> str:
    """Pass element = ideal reference minus load-current-dependent dropout (sensed with a 0 V source), first-order loop lag, finite PSRR."""
    kp = 10 ** (-v["psrr"] / 20)
    rl = 1e3
    cl = 1.0 / (_PI2 * rl * v["fbw"])
    return f"""* {name}: {ASSUMED}: Vset={v['vset']:g} dropout={v['vdo0']:g}+{v['rdo']:g}*I Iq={v['iq']:g} PSRR={v['psrr']:g} dB loop BW={v['fbw']:g} Hz
.subckt {name} in gnd out en
Ren en in 1meg
Bq in gnd I={v['iq']:g}
Rp in inlp 1k
Cp inlp gnd {1.0 / (_PI2 * 1e3 * 100):g}
Ben ena 0 V=0.5*(1+tanh((v(en)-v(gnd)-1.0)/0.1))
Bref ref gnd V=v(ena)*(0.5*(({v['vset']:g}+{v['tc']:g}*(temper-27))+(v(in)-v(gnd)-{v['vdo0']:g}-{v['rdo']:g}*abs(i(Vsn)))-sqrt((({v['vset']:g}+{v['tc']:g}*(temper-27))-(v(in)-v(gnd)-{v['vdo0']:g}-{v['rdo']:g}*abs(i(Vsn))))^2+1e-4))+{kp:g}*(v(in)-v(inlp)))
Rl ref rl {rl:g}
Cl rl gnd {cl:g}
Bpass in rb V=v(in)-v(rl)
Vsn rb out 0
.ends {name}"""


def converter_subckt(name: str, v: dict, avg: bool) -> str:
    """Voltage-mode PWM converter, SW pin, type-II compensation, soft start. Switching (default) or CCM-averaged."""
    buck = v["mode"] == "buck"
    ctl = "min(max(v(vc),0.02),0.95)" if not buck else f"min(max(v(vc)*{v['vnom']:g}/max(v(vin)-v(gnd),1),0.02),0.95)"
    if avg and buck:
        sw = (f"Bd dd gnd V={ctl}*v(ss)\nBsw swi gnd V=v(dd)*(v(vin)-v(gnd))\nVsns swi swr 0\nRds swr sw {v['rds']:g}\nBin vin gnd I=v(dd)*i(Vsns)\n")
    else:
        avg = False
        sw = (f"Bd dd gnd V={ctl}*v(ss)\nBpwm pwm gnd V=v(ramp)<v(dd)?1:0\n"
              + (f"S1 vin swr pwm gnd SWM\nRds swr sw {v['rds']:g}\n" if buck else f"S1 swr gnd pwm gnd SWM\nRds sw swr {v['rds']:g}\n"))
    return f"""* {name}: {ASSUMED}: {v['mode']} {'CCM-averaged (ignores diode drop/DCM)' if avg else 'switching'} fsw={v['fsw']:g} Vref={v['vref']:g} Rds={v['rds']:g} Iq={v['iq']:g}
.subckt {name} vin gnd sw fb en
Ren en vin 1meg
Iq vin gnd DC {v['iq']:g}
Bramp ramp gnd V=time*{v['fsw']:g}-floor(time*{v['fsw']:g})
Bss ss gnd V=min(1,time/1m)*(v(en)-v(gnd)>1.0?1:0)*(v(vin)-v(gnd)>{v['vinmin']:g}?1:0)
Bgm gnd vc I={v['gm']:g}*({v['vref']:g}-(v(fb)-v(gnd)))
Rc vc vz {v['rc']:g}
Cc vz gnd {v['cc']:g}
Cp vc gnd 20p
Rleak vc gnd 10meg
Dh vc vh DCL
Vh vh gnd 1.0
{sw}
.model SWM SW(VT=0.5 VH=0.05 RON=1m ROFF=10meg)
.model DCL D(IS=1e-14)
.ends {name}"""


def logic_subckt(kind: str) -> str:
    """Behavioral gate: supply-relative thresholds, XSPICE digital core (d_* models), 20 mA-class push-pull output."""
    expr = {"and": "a1 a2 and", "nand": "a1 a2 nand", "or": "a1 a2 or", "xor": "a1 a2 xor"}
    if kind == "not":
        core = "Ainv [ad] [yd] dinv\n.model dinv d_inverter(rise_delay=2n fall_delay=2n)"
        ins = "Bin a1 0 V=(v(a)-v(gnd))>0.5*(v(vcc)-v(gnd))?1:0\nAbr1 [a1] [ad] adc1"
    else:
        model = {"and": "d_and", "nand": "d_nand", "or": "d_or", "xor": "d_xor"}[kind]
        core = f"Acore [ad bd] [yd] dg\n.model dg {model}(rise_delay=2n fall_delay=2n)"
        ins = ("Bin a1 0 V=(v(a)-v(gnd))>0.5*(v(vcc)-v(gnd))?1:0\nBinb b1 0 V=(v(b)-v(gnd))>0.5*(v(vcc)-v(gnd))?1:0\n"
               "Abr1 [a1 b1] [ad bd] adc1")
    pins = "a gnd y vcc" if kind == "not" else "a b gnd y vcc"
    return f"""* 74LVC1G {kind}: {ASSUMED}: supply-relative thresholds, tpd 2 ns, Ron 25 ohm
.subckt G_{kind.upper()} {pins}
{ins}
.model adc1 adc_bridge(in_low=0.4 in_high=0.6)
{core}
Abr2 [yd] [ya] dac1
.model dac1 dac_bridge(out_low=0 out_high=1)
Bo oi 0 V=v(gnd)+v(ya)*(v(vcc)-v(gnd))
Ro oi y 25
Iq vcc gnd DC 1u
.ends G_{kind.upper()}"""


DFF_SUBCKT = f"""* 74LVC1G79 D flip-flop: {ASSUMED}: positive edge, supply-relative thresholds
.subckt G_DFF d clk gnd q vcc
Bd d1 0 V=(v(d)-v(gnd))>0.5*(v(vcc)-v(gnd))?1:0
Bc c1 0 V=(v(clk)-v(gnd))>0.5*(v(vcc)-v(gnd))?1:0
Abr1 [d1 c1] [dd cd] adc1
.model adc1 adc_bridge(in_low=0.4 in_high=0.6)
Aff dd cd zd zd qd nqd ff
.model ff d_dff(clk_delay=3n rise_delay=3n fall_delay=3n)
Apd zd pd
.model pd d_pulldown(load=1p)
Abr2 [qd] [qa] dac1
.model dac1 dac_bridge(out_low=0 out_high=1)
Bo oi 0 V=v(gnd)+v(qa)*(v(vcc)-v(gnd))
Ro oi q 25
Iq vcc gnd DC 1u
.ends G_DFF"""

NE555_SUBCKT = f"""* NE555 timer: {ASSUMED}: 5k divider, comparators, XSPICE SR latch, discharge switch Ron=10, output Ron~15 / drops 1.7 V from VCC, Iq=3 mA
.subckt NE555 gnd trig out rst cont thr dis vcc
R1 vcc cont 5k
R2 cont n3 5k
R3 n3 gnd 5k
Bth cth 0 V=v(thr)>v(cont)?1:0
Btr ctr 0 V=v(trig)<v(n3)?1:0
Brs crs 0 V=(v(rst)-v(gnd))<0.7?1:0
Bs sg 0 V=(v(ctr)>0.5&&v(cth)<0.5&&v(crs)<0.5)?1:0
Br rg 0 V=(v(cth)>0.5||v(crs)>0.5)?1:0
Abr [sg rg] [sd rd] adc1
.model adc1 adc_bridge(in_low=0.4 in_high=0.6)
Alat sd rd ena zd zd qd nqd lat
.model lat d_srlatch(sr_delay=5n)
Apu ena pu
.model pu d_pullup(load=1p)
Apd zd pd
.model pd d_pulldown(load=1p)
Abr2 [qd] [qa] dac1
.model dac1 dac_bridge(out_low=0 out_high=1)
Bout oi 0 V=v(gnd)+0.1+v(qa)*(v(vcc)-v(gnd)-1.8)
Ro oi out 15
Bqn qn 0 V=1-v(qa)
Sd dis gnd qn 0 SWD
.model SWD SW(VT=0.5 VH=0.1 RON=10 ROFF=1e9)
Iq vcc gnd DC 3m
Rrst rst vcc 100k
.ends NE555"""


def adc_subckt(v: dict) -> str:
    return f"""* MCP3201-like SAR ADC input stage: {ASSUMED}: {v['bits']}-bit, fs={v['fs']:g}, sample cap {v['cs']:g} F through Rsw={v['rsw']:g} ohm closed for tacq={v['tacq']:g} s per conversion.
* DOUT is an ANALOG pin here: the quantized, held code reconstructed as a voltage (no SPI protocol).
.subckt ADC12 vref inp inn vss cs dout clk vdd
Bclk ck 0 V=(time-floor(time*{v['fs']:g})/{v['fs']:g})<{v['tacq']:g}?1:0
S1 inp vs ck 0 SWS
Rsw vs vsi {v['rsw']:g}
Cs vsi inn {v['cs']:g}
Rleak vsi inn 1e9
.model SWS SW(VT=0.5 VH=0.1 RON=0.001 ROFF=1e10)
Bdo dout 0 V=floor(max(min((v(vsi)-v(inn))/max(v(vref)-v(vss),1e-3),0.9999),0)*{2 ** v['bits']})/{2 ** v['bits']}*(v(vref)-v(vss))
Iq vdd vss DC 0.3m
.ends ADC12"""


DAC_SUBCKT = f"""* MCP4725-like 12-bit DAC: {ASSUMED}: output = VDD*code/4096 (code from the part value 'code=N'), buffer Rout=1 ohm, 6 us settling
.subckt DAC12 out vss vdd sda scl a0 code=2048
Bt tgt vss V=floor(code)/4096*(v(vdd)-v(vss))
Rt tgt tl 1k
Ct tl vss 2.2n
Eb tb vss tl vss 1
Ro tb out 1
Iq vdd vss DC 0.2m
.ends DAC12"""

HBRIDGE_SUBCKT = f"""* DRV8871-like brushed-DC H-bridge: {ASSUMED}: IN1/IN2 logic (1.5 V threshold): 10 forward, 01 reverse, 11 brake (both low-side FETs on), 00 coast (all FETs off); Rds(HS+LS)=0.565, body diodes.
* Truth table and ILIM interface follow TI DRV8871 datasheet Rev B, Table 1, §7.3.1. Current regulation/timing/protection are not modeled.
.subckt HBRIDGE gnd in1 in2 vm out1 out2
Bl1 l1 0 V=(v(in1)-v(gnd))>1.5?0:(v(in2)-v(gnd))>1.5?1:0
Bl2 l2 0 V=(v(in2)-v(gnd))>1.5?0:(v(in1)-v(gnd))>1.5?1:0
Bb b 0 V=((v(in1)-v(gnd))>1.5&&(v(in2)-v(gnd))>1.5)?1:0
Bh1c h1c 0 V=((v(in1)-v(gnd))>1.5&&(v(in2)-v(gnd))<=1.5)?1:0
Bh2c h2c 0 V=((v(in2)-v(gnd))>1.5&&(v(in1)-v(gnd))<=1.5)?1:0
Sh1 vm o1 h1c 0 SWH
Sl1 o1 gnd l1 0 SWL
Sb1 o1 gnd b 0 SWL
Sh2 vm o2 h2c 0 SWH
Sl2 o2 gnd l2 0 SWL
Sb2 o2 gnd b 0 SWL
Dh1 o1 vm DBD
Dl1 gnd o1 DBD
Dh2 o2 vm DBD
Dl2 gnd o2 DBD
Rout1 o1 out1 1m
Rout2 o2 out2 1m
Iq vm gnd DC 3m
.model SWH SW(VT=0.5 VH=0.1 RON=0.3 ROFF=10meg)
.model SWL SW(VT=0.5 VH=0.1 RON=0.265 ROFF=10meg)
.model DBD D(IS=1e-9 N=1.2 RS=0.1 CJO=100p BV=60)
.ends HBRIDGE"""


# ngspice treats a node called `gnd` as GLOBAL ground even inside a subcircuit, which silently breaks floating "gnd" pins (LM317 ADJ).
_ng = lambda t: re.sub(r"\bgnd\b", "gn", t)
_fn = lambda f: (lambda *a, **k: _ng(f(*a, **k)))
opamp_subckt, comparator_subckt, ldo_subckt, converter_subckt, logic_subckt, adc_subckt = (
    _fn(f) for f in (opamp_subckt, comparator_subckt, ldo_subckt, converter_subckt, logic_subckt, adc_subckt))
DFF_SUBCKT, NE555_SUBCKT, DAC_SUBCKT, HBRIDGE_SUBCKT = _ng(DFF_SUBCKT), _ng(NE555_SUBCKT), _ng(DAC_SUBCKT), _ng(HBRIDGE_SUBCKT)


# ---------------------------------------------------------------- netlist emission for catalogue parts
def _val(p: dict, default: str = "") -> str:
    return str(p.get("value", "") or default).strip()


def spice_lines(p: dict, pn, models: dict[str, str], sense: bool = False) -> list[str] | None:
    """SPICE for a catalogue part or None when the generic code in circuit.py handles it. `pn(ref, pin_number)` -> node.
    models: name -> text (deduplicated .model / .subckt). sense=True inserts 0 V current-sense sources on IC supply/output pins."""
    lib, r = p["lib"], p["ref"]
    info = PARTS.get(lib)
    v = _val(p)
    if lib == "Device:LED" and v.lower() in LEDS:
        vf, is_, _ = LEDS[v.lower()]
        models[f"DLED_{v.lower()}"] = f".model DLED_{v.lower()} D(IS={is_:g} N=1.9 RS=3 CJO=30p BV=5) ; {v} LED, Vf~{vf} V at 10 mA (assumption)"
        return [f"D_{r} {pn(r, 2)} {pn(r, 1)} DLED_{v.lower()}"]
    if lib == "Device:D" and v in DIODES:
        models[f"D_{v}"] = f".model D_{v} {DIODES[v][0]} ; {v}-like (assumption)"
        return [f"D_{r} {pn(r, 2)} {pn(r, 1)} D_{v}"]
    if lib.startswith("Transistor_BJT") and v in BJTS and v:
        b = BJTS[v]
        kind = "NPN" if "NPN" in lib else "PNP"
        bf = float(p.get("bf", b["bf"]))
        models[f"QM_{r}"] = f".model QM_{r} {kind}(IS=1e-14 BF={bf:g} VAF=100 CJE=8p CJC=4p TF=0.4n) ; {v}-like BJT, BF={bf:g} (assumption)"
        return [f"Q_{r} {pn(r, 3)} {pn(r, 2)} {pn(r, 1)} QM_{r}"]
    if not info:
        return None
    k, ro = info["kind"], info["roles"]
    n = lambda role: pn(r, ro[role])
    if k == "cap_pol":
        c = parse_value(v)
        esr = min(max(2.2e-5 / c, 0.02), 3.0)
        return [f"C_{r} {n('p')} {r}_m {v}", f"R_{r}_esr {r}_m {n('n')} {esr:g} ; ESR from harness table (low-ESR electrolytic ~22 uOhm.F, assumed)"]
    if k == "ind_pwr":
        L = parse_value(v)
        dcr, _ = ind_params(L)
        return [f"L_{r} {n('a')} {r}_m {v}", f"R_{r}_dcr {r}_m {n('b')} {dcr:g} ; DCR from harness table (assumed)"]
    if k == "diode":
        key = v or "1N5819"
        if key not in DIODES:
            key = "1N5819"
        models[f"D_{key}"] = f".model D_{key} {DIODES[key][0]} ; {key}-like (assumption)"
        return [f"D_{r} {n('a')} {n('k')} D_{key}"]
    if k == "zener":
        vz = zener_voltage(v)
        models[f"DZ_{r}"] = f".model DZ_{r} D(IS=1e-14 N=1.0 RS=2 BV={vz:g} IBV=5m NBV=1.0 CJO=50p) ; Zener {vz:g} V (assumption)"
        return [f"D_{r} {n('a')} {n('k')} DZ_{r}"]
    if k == "pot":
        tot = parse_value(v.split()[0] if v else "10k")
        pos = min(max(float(p.get("wiper", 0.5)), 0.001), 0.999)
        return [f"R_{r}_a {n('a')} {n('w')} {tot * (1 - pos):g}", f"R_{r}_b {n('w')} {n('b')} {tot * pos:g}"]
    if k == "xtal":
        f0 = parse_value(v.rstrip("Hh").replace("M", "meg") if v else "8meg")
        cm = 20e-15
        lm = 1 / ((_PI2 * f0) ** 2 * cm)
        return [f"C_{r}_0 {n('a')} {n('b')} 5p", f"L_{r}_m {n('a')} {r}_x1 {lm:g}", f"C_{r}_m {r}_x1 {r}_x2 {cm:g}", f"R_{r}_m {r}_x2 {n('b')} 40 ; crystal motional branch (assumed 20 fF, 40 ohm, C0 5 pF)"]
    if k == "xfmr":
        lp, ratio, kc = xfmr_params(v)
        ls = lp * ratio ** 2
        return [f"L_{r}_p {n('pa')} {n('pb')} {lp:g}", f"L_{r}_s {n('sa')} {n('sb')} {ls:g}", f"K_{r} L_{r}_p L_{r}_s {kc:g}"]
    if k == "switch":
        mode = v.lower() or "open"
        models["SWSW"] = ".model SWSW SW(VT=0.5 VH=0.1 RON=0.01 ROFF=1e12)"
        if mode == "closed":
            return [f"R_{r} {n('a')} {n('b')} 0.01"]
        mo = re.fullmatch(r"open@(.+)", mode)         # circ1: a normally-closed contact (E-stop) that opens at a given time
        if mo:
            t = parse_value(mo.group(1))
            return [f"V_{r}_c {r}_ctl 0 PWL(0 1 {t:g} 1 {t * 1.0001 + 1e-9:g} 0)", f"S_{r} {n('a')} {n('b')} {r}_ctl 0 SWSW"]
        m = re.fullmatch(r"close@(.+)", mode)
        if m:
            t = parse_value(m.group(1))
            return [f"V_{r}_c {r}_ctl 0 PWL(0 0 {t:g} 0 {t * 1.0001 + 1e-9:g} 1)", f"S_{r} {n('a')} {n('b')} {r}_ctl 0 SWSW"]
        return [f"R_{r} {n('a')} {n('b')} 1e12"]
    if k == "relay":
        vnom, rcoil = relay_params(v)
        models["SWRLY"] = ".model SWRLY SW(VT=0.7 VH=0.15 RON=0.05 ROFF=1e12)"
        c1, c2 = n("c1"), n("c2")
        return [f"R_{r}_coil {c1} {r}_cm {rcoil:g}", f"L_{r}_coil {r}_cm {c2} 0.1 ; coil inductance (assumed)",
                f"S_{r}_no {n('com')} {n('no')} {c1} {c2} SWRLY", f"S_{r}_nc {n('com')} {n('nc')} {c2} {c1} SWRLY"]
    if k in ("nmos", "pmos"):
        key = variant_key(p)
        m = MOSFETS[key]
        sgn = 1 if k == "nmos" else -1
        w = 1.0 / (m["rds"] * 5.0 * abs(m["vgs_t"] - abs(m["vto"]))) * 1e-6
        models[f"MM_{key}"] = (f".model MM_{key} {'NMOS' if k == 'nmos' else 'PMOS'}(LEVEL=1 VTO={m['vto']:g} KP=5 LAMBDA=0.01) ; {key}-like, "
                               f"Rds(on) {m['rds']:g} ohm @ |Vgs|={m['vgs_t']:g} V (assumption)")
        models["DBODY"] = ".model DBODY D(IS=1e-10 N=1.1 RS=0.02 CJO=1p BV=1000)"
        d, g, s = n("d"), n("g"), n("s")
        lines = [f"M_{r} {d} {g} {s} {s} MM_{key} W={w:g} L=1u", f"C_{r}_gs {g} {s} {m['ciss'] - m['crss']:g}", f"C_{r}_gd {g} {d} {m['crss']:g}"]
        lines.append(f"D_{r}_bd {s} {d} DBODY" if k == "nmos" else f"D_{r}_bd {d} {s} DBODY")
        return lines
    if k == "jfet":
        models["JF"] = f".model JF NJF(VTO={JFET['vto']:g} BETA={JFET['beta']:g} LAMBDA={JFET['lam']:g} CGS=5p CGD=2p) ; generic N-JFET (assumption)"
        return [f"J_{r} {n('d')} {n('g')} {n('s')} JF"]
    if k in ("conn", "mcu"):
        return []
    S = lambda role: (f"{r}_{role}_i" if sense else n(role))

    def sens(role, into=True):
        return [f"V_S_{r}_{role} {n(role)} {r}_{role}_i 0"] if sense else []
    if k in _EXT_KINDS:      # circ1 parts extension (tools/parts_ext.py)
        from . import parts_ext
        return parts_ext.spice(k, p, n, S, sens, models, ro)
    if k == "opamp":
        key = v or "OPAMP_GEN"
        if key in COMPARATORS:
            models[f"CMP_{key}"] = comparator_subckt(key, COMPARATORS[key])
            return [f"X_{r} {n('inp')} {n('inn')} {S('vcc')} {S('vee')} {S('out')} {key}"] + sens("vcc") + sens("vee") + sens("out")
        if key in OPAMPS:
            models[f"OA_{key}"] = opamp_subckt(key, OPAMPS[key])
            return [f"X_{r} {n('inp')} {n('inn')} {S('vcc')} {S('vee')} {S('out')} {key}"] + sens("vcc") + sens("vee") + sens("out")
        return None
    if k == "reg":
        key = variant_key(p)
        rp = reg_params(p)
        nm = key if key in REGS else "L" + key[1:]
        models[f"LDO_{nm}"] = ldo_subckt(nm, rp)
        gnd = n("adj") if rp.get("adj") else n("gnd")
        en = n("en") if "en" in ro else f"{r}_en"
        extra = [] if "en" in ro else [f"R_{r}_en {r}_en {S('in')} 1"]
        return [f"X_{r} {S('in')} {gnd} {S('out')} {en} {nm}"] + extra + sens("in") + sens("out")
    if k in ("buck", "boost"):
        key = CONV_DEFAULT[lib]
        cv = CONVERTERS[key]
        avg = "avg" in v.lower().split()
        nm = f"{key.replace('-', '_')}{'_AVG' if avg else ''}"
        models[f"CV_{nm}"] = converter_subckt(nm, cv, avg)
        en = n("en") if "en" in ro else f"{r}_en"
        return [f"X_{r} {S('in')} {n('gnd')} {S('sw')} {n('fb')} {n('en')} {nm}"] + sens("in") + sens("sw")
    if k == "ne555":
        models["NE555"] = NE555_SUBCKT
        return [f"X_{r} {n('gnd')} {n('trig')} {S('out')} {n('rst')} {n('cont')} {n('thr')} {n('dis')} {S('vcc')} NE555"] + sens("vcc") + sens("out")
    if k == "gate":
        kind = info["gate"]
        models[f"G_{kind}"] = logic_subckt(kind)
        pins = (f"{n('a')} {n('gnd')} {n('y')} {S('vcc')}" if kind == "not" else f"{n('a')} {n('b')} {n('gnd')} {n('y')} {S('vcc')}")
        return [f"X_{r} {pins} G_{kind.upper()}"] + sens("vcc")
    if k == "dff":
        models["G_DFF"] = DFF_SUBCKT
        return [f"X_{r} {n('d')} {n('clk')} {n('gnd')} {n('q')} {S('vcc')} G_DFF"] + sens("vcc")
    if k == "adc":
        models["ADC12"] = adc_subckt(dict(bits=12, fs=float(p.get("fs", 100e3)), tacq=1.0e-6, cs=12e-12, rsw=1e3))
        return [f"X_{r} {n('vref')} {n('inp')} {n('inn')} {n('vss')} {n('cs')} {n('dout')} {n('clk')} {S('vdd')} ADC12"] + sens("vdd")
    if k == "dac":
        models["DAC12"] = DAC_SUBCKT
        code = re.search(r"code=(\d+)", v)
        return [f"X_{r} {S('out')} {n('vss')} {S('vdd')} {n('sda')} {n('scl')} {n('a0')} DAC12 code={code.group(1) if code else 2048}"] + sens("vdd") + sens("out")
    if k == "hbridge":
        models["HBRIDGE"] = HBRIDGE_SUBCKT
        return ([f"X_{r} {n('gnd')} {n('in1')} {n('in2')} {S('vm')} {S('out1')} {S('out2')} HBRIDGE"] + sens("vm") + sens("out1") + sens("out2")
                + [f"R_{r}_ilim {n('ilim')} {n('gnd')} 1e9"])
    return None


def ind_params(L: float) -> tuple[float, float]:
    """(DCR ohm, Isat A) of a shielded power inductor of inductance L, harness table (assumed typical)."""
    return 0.04 * math.sqrt(L / 10e-6), 4.0 * math.sqrt(10e-6 / L)


def zener_voltage(v: str) -> float:
    m = re.search(r"(\d+)V(\d+)", v.upper())
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.search(r"(\d+(?:\.\d+)?)", v)
    return float(m.group(1)) if m else 5.1


def xfmr_params(v: str) -> tuple[float, float, float]:
    """value 'Lp ratio k' e.g. '10m 1:2 0.98' -> (Lp, n = Ns/Np, k)."""
    parts = v.split()
    lp = parse_value(parts[0]) if parts else 10e-3
    ratio = 1.0
    if len(parts) > 1 and ":" in parts[1]:
        a, b = parts[1].split(":")
        ratio = float(b) / float(a)
    return lp, ratio, float(parts[2]) if len(parts) > 2 else 0.98


def relay_params(v: str) -> tuple[float, float]:
    m = re.search(r"(\d+(?:\.\d+)?)V", v.upper())
    vn = float(m.group(1)) if m else 5.0
    return vn, {5.0: 70.0, 12.0: 400.0, 24.0: 1600.0}.get(vn, vn * vn / 0.36)


# ---------------------------------------------------------------- ratings check
class Stress:
    __slots__ = ("ref", "cls", "what", "value", "limit", "ratio", "detail")

    def __init__(self, ref, cls, what, value, limit):
        self.ref, self.cls, self.what, self.value, self.limit = ref, cls, what, float(value), float(limit)
        self.ratio = float(abs(value) / limit) if limit else float("inf")
        self.detail = f"{ref} {what}: {value:.4g} vs limit {limit:.4g} ({self.ratio * 100:.0f}%)"


def _mean(a, w):
    return float(a[w].mean()) if a.size > 1 else float(a.mean())


def rating_stresses(c, V, ta: float = 25.0, window: tuple[int, int] | None = None, branch: dict | None = None) -> list[Stress]:
    """Stress of every catalogue part. V(expr) -> numpy array of an ngspice expression (v(node), i(v_x), @d_x[id] ...); 'time' not needed.
    Pass 1 with a recorder V collects expressions; pass 2 computes. Peaks use the whole run, averages use the last half (or `window` slice)."""
    import numpy as np
    from .circuit import pin_node
    out: list[Stress] = []
    vn = lambda ref, pin: V(f"v({pin_node(c, ref, pin)})") if pin_node(c, ref, pin) != "0" else np.zeros_like(V("time"))
    sl = lambda a: a[slice(*window)] if window and a.size > 4 else a[a.size // 2:] if a.size > 8 else a
    def P(a):          # worst sustained average: peak of a moving average over 1/20 of the run (catches a load step; ripple cycles average out)
        a = np.asarray(a, float)
        a = a[a.size // 2:] if a.size >= 40 else a          # sustained stress: second half of the run (start-up inrush shows in the peak checks only)
        k = max(1, a.size // 20)
        return float(np.convolve(a, np.ones(k) / k, mode="valid").max()) if a.size >= 20 else float(a.mean())
    pk = lambda a: float(np.abs(a).max())
    for p in c.parts:
        ref, lib, val = p["ref"], p["lib"], _val(p)
        k = part_kind(p)
        if k is None:
            continue
        info = PARTS.get(lib) or {}
        ro = info.get("roles", {})
        pin = lambda role: ro[role]
        vv = lambda role: vn(ref, ro[role])
        isn = lambda role: V(f"i(v_s_{ref.lower()}_{role})")
        if k == "res":
            pw, vmax, _ = r_pkg(p)
            R = parse_value(val)
            d = vn(ref, "1") - vn(ref, "2")
            out += [Stress(ref, "res", "power W", P(d * d) / R, pw), Stress(ref, "res", "voltage V", pk(d), vmax)]
            if branch is not None:
                branch[ref] = max(branch.get(ref, 0.0), math.sqrt(P(d * d)) / R)
        elif k in ("cap", "cap_pol"):
            d = vn(ref, ro["p"] if k == "cap_pol" else "1") - vn(ref, ro["n"] if k == "cap_pol" else "2")
            vr = cap_vr(p)
            out.append(Stress(ref, "cap", "voltage V", pk(d), vr))
            if k == "cap_pol":
                out.append(Stress(ref, "cap", "reverse V", max(0.0, float(-d.min())), 1.0))
                esr = min(max(2.2e-5 / parse_value(val), 0.02), 3.0)
                m = V(f"v({ref}_m)")
                irms = math.sqrt(P((m - vn(ref, ro["n"])) ** 2)) / esr
                out.append(Stress(ref, "cap", "ripple current Arms", irms, math.sqrt(0.1 / esr)))
        elif k in ("ind", "ind_pwr"):
            L = parse_value(val)
            _, isat = ind_params(L) if k == "ind_pwr" else (0, 1e9)
            i = V(f"i(l_{ref.lower()})")
            if branch is not None:
                branch[ref] = max(branch.get(ref, 0.0), math.sqrt(P(i * i)))
            if k == "ind_pwr":
                out += [Stress(ref, "ind", "peak current A (saturation)", pk(i), isat), Stress(ref, "ind", "RMS current A (heating)", math.sqrt(P(i * i)), 1.3 * isat)]
        elif k == "diode":
            if lib == "Device:LED":
                a, kk = vn(ref, "2"), vn(ref, "1")
                i = V(f"@d_{ref.lower()}[id]")
                out += [Stress(ref, "diode", "LED forward current A", max(P(i), 0.0), LEDS.get(val.lower(), LEDS["red"])[2] if val.lower() in LEDS else 0.03),
                        Stress(ref, "diode", "LED reverse V", max(0.0, float((kk - a).max())), 5.0)]
            else:
                key = val if val in DIODES else "1N5819" if lib == "Device:D_Schottky" else None
                if key is None:
                    continue
                rt = DIODES[key][1]
                a, kk = vn(ref, "2"), vn(ref, "1")
                i = V(f"@d_{ref.lower()}[id]")
                if branch is not None:
                    branch[ref] = max(branch.get(ref, 0.0), max(P(i), 0.0))
                out += [Stress(ref, "diode", "average forward current A", max(P(i), 0.0), rt["i_avg"]), Stress(ref, "diode", "peak forward current A", max(float(i.max()), 0.0), rt["i_pk"]),
                        Stress(ref, "diode", "reverse voltage V", max(0.0, float((kk - a).max())), rt["vr"])]
        elif k == "zener":
            a, kk = vn(ref, ro["a"]), vn(ref, ro["k"])
            i = V(f"@d_{ref.lower()}[id]")
            out += [Stress(ref, "diode", "zener power W", P((a - kk) * i), 0.5), Stress(ref, "diode", "forward current A", max(float(i.max()), 0.0), 0.2)]
        elif k == "bjt":
            b = BJTS.get(val, BJTS[""])
            ic, ib = V(f"@q_{ref.lower()}[ic]"), V(f"@q_{ref.lower()}[ib]")
            vc, vb, ve = vn(ref, "3"), vn(ref, "2"), vn(ref, "1")
            pd = P((vc - ve) * ic + (vb - ve) * ib)
            pmax = b["pd"] * (b["tjmax"] - ta) / (b["tjmax"] - 25.0)
            out += [Stress(ref, "bjt", "collector current A", pk(ic), b["ic"]), Stress(ref, "bjt", "Vce V", pk(vc - ve), b["vce"]), Stress(ref, "bjt", "power W", abs(pd), pmax)]
        elif k in ("nmos", "pmos", "jfet"):
            m = MOSFETS[variant_key(p)] if k != "jfet" else JFET
            idn = V(f"@m_{ref.lower()}[id]") if k != "jfet" else V(f"@j_{ref.lower()}[id]")
            d_, g_, s_ = vv("d"), vv("g"), vv("s")
            pd = P((d_ - s_) * idn)
            if k != "jfet":
                ibd = V(f"@d_{ref.lower()}_bd[id]")
                pd += P(np.abs(ibd) * 0.7)
                # circ1: a body diode that carries the sustained current while the channel does not = FET wired upside down (drain/source swapped) or never enhanced
                out.append(Stress(ref, "fet", "body-diode carries sustained current: drain/source swapped? (pin numbers differ per package)", max(0.0, P(np.abs(ibd)) - 3 * P(np.abs(idn))), 0.05))
            if branch is not None:
                branch[ref] = max(branch.get(ref, 0.0), math.sqrt(P(idn * idn)))
            pmax = m["pd"] * (m["tjmax"] - ta) / (m["tjmax"] - 25.0) if k != "jfet" else m["pd"]
            vds_lim = m.get("vds", 35)
            # circ1: continuous rating applies to the RMS (heating) current; instantaneous peaks (capacitor discharge, switching edges) are judged against a pulsed rating (assumed 4x continuous,
            # library-typical: datasheet IDM is 3-8x ID) - a 1 uF capacitor dumped through a small FET is not a 115 mA continuous overload
            out += [Stress(ref, "fet", "drain current A (RMS vs continuous rating)", math.sqrt(P(idn * idn)), m["id"]),
                    Stress(ref, "fet", "drain current A (peak vs pulsed rating = 4x continuous, assumed)", pk(idn), 4.0 * m["id"]), Stress(ref, "fet", "Vds V", pk(d_ - s_), vds_lim),
                    Stress(ref, "fet", "Vgs V", pk(g_ - s_), m["vgs"]), Stress(ref, "fet", "power W", abs(pd), pmax)]
        elif k == "reg":
            rp = reg_params(p)
            vin, vout, vg = vv("in"), vv("out"), (vv("adj") if rp.get("adj") else vv("gnd"))
            iin, iout = isn("in"), -isn("out")
            pd = P(vin * iin - vout * iout) if not rp.get("adj") else P((vin - vout) * iout + vin * iin * 0 + (vin - vg) * 50e-6)
            tj = ta + max(pd, 0) * rp["theta"]
            vset = rp["vset"]
            out += [Stress(ref, "reg", "input voltage V", pk(vin - vg), rp["vinmax"]), Stress(ref, "reg", "output current A", pk(iout), rp["imax"]),
                    Stress(ref, "reg", f"junction temperature C (Ta={ta:g}, theta={rp['theta']:g} K/W, Pd={pd:.3g} W)", tj, rp["tjmax"]),
                    Stress(ref, "reg", "lost regulation (dropout): shortfall vs 3 % of Vset", max(0.0, vset - float(sl(vout - vg).min())), 0.03 * vset)]
            if rp.get("vio"):
                out.append(Stress(ref, "reg", "input-output differential V", pk(vin - vout), rp["vio"]))
        elif k in ("buck", "boost"):
            cv = CONVERTERS[CONV_DEFAULT[lib]]
            vin = vv("in") - vv("gnd")
            iin, isw = isn("in"), isn("sw")
            pd = P(vv("in") * iin + vv("sw") * isw)
            out += [Stress(ref, "reg", "input voltage V", pk(vin), cv["vinmax"]), Stress(ref, "reg", "switch current A", pk(isw), cv["ilim"]),
                    Stress(ref, "reg", f"junction temperature C (Ta={ta:g}, Pd={pd:.3g} W)", ta + max(pd, 0) * cv["theta"], cv["tjmax"])]
            if "vout_max" in cv:
                out.append(Stress(ref, "reg", "switch node voltage V", pk(vv("sw")), cv["vout_max"]))
        elif k == "opamp":
            key = val or "OPAMP_GEN"
            vm = (OPAMPS.get(key) or COMPARATORS.get(key) or {"vmax": 36, "iout": 0.02})
            out.append(Stress(ref, "ic", "supply voltage V", pk(vv("vcc") - vv("vee")), vm["vmax"]))
            if key in OPAMPS or key in COMPARATORS:
                out.append(Stress(ref, "ic", "output current A", pk(isn("out")), vm["iout"]))
        elif k in ("gate", "dff"):
            out.append(Stress(ref, "ic", "supply voltage V", pk(vv("vcc") - vv("gnd")), 5.5))
        elif k == "ne555":
            out += [Stress(ref, "ic", "supply voltage V", pk(vv("vcc") - vv("gnd")), 16.0), Stress(ref, "ic", "output current A", pk(isn("out")), 0.2)]
        elif k == "adc":
            vd = vv("vdd") - vv("vss")
            out += [Stress(ref, "ic", "supply voltage V", pk(vd), 5.5), Stress(ref, "ic", "analog input above VDD (+0.3 V)", max(0.0, float((vv("inp") - vv("vdd")).max()) + 0.0), 0.3),
                    Stress(ref, "ic", "analog input below VSS (-0.3 V)", max(0.0, float((vv("vss") - vv("inp")).max())), 0.3)]
        elif k == "dac":
            out += [Stress(ref, "ic", "supply voltage V", pk(isn("vdd") * 0 + vv("vdd") - vv("vss")), 6.0), Stress(ref, "ic", "output current A", pk(isn("out")), 0.025)]
        elif k == "hbridge":
            out += [Stress(ref, "ic", "motor supply V", pk(vv("vm") - vv("gnd")), 45.0), Stress(ref, "ic", "output current A", max(pk(isn("out1")), pk(isn("out2"))), 3.6)]
        elif k == "relay":
            vnom, _ = relay_params(val)
            out.append(Stress(ref, "ic", "coil voltage V", pk(vv("c1") - vv("c2")), 1.1 * vnom))
        elif k == "pot":
            tot = parse_value(val.split()[0] if val else "10k")
            out.append(Stress(ref, "ic", "power W", P((vv("a") - vv("b")) ** 2) / tot, 0.5))
        elif k in _EXT_KINDS:
            from types import SimpleNamespace
            from . import parts_ext
            out += parts_ext.stresses(k, p, SimpleNamespace(ref=ref, ro=ro, vv=vv, vn=vn, isn=isn, V=V, P=P, pk=pk, ta=ta, Stress=Stress, np=np, val=val, branch=branch))
    return out


def rate_summary(stresses: list[Stress]) -> dict[str, tuple[float, str]]:
    """{rate:<class>: (worst ratio, worst detail)} for every class that has parts, plus rate_worst."""
    res: dict[str, tuple[float, str]] = {}
    for s in stresses:
        cur = res.get(f"rate:{s.cls}")
        if cur is None or s.ratio > cur[0]:
            res[f"rate:{s.cls}"] = (s.ratio, s.detail)
    if res:
        w = max(res.values(), key=lambda x: x[0])
        res["rate_worst"] = w
    return res


# ---------------------------------------------------------------- circ1 parts extension (protection, sensing, charging, sensors)
from . import parts_ext as _px  # noqa: E402

PARTS.update(_px.NEW_PARTS)
KIND_CLASS.update(_px.NEW_KIND_CLASS)
IC_KINDS |= _px.NEW_IC_KINDS
_EXT_KINDS = set(_px.NEW_KIND_CLASS)
EXTRA_LIBS |= set(_px.NEW_PARTS)
