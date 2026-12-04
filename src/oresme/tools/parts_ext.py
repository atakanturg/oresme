"""circ1 parts extension: protection, sensing, charging and sensor parts with REAL KiCad symbols and BEHAVIORAL SPICE models.

EVIDENCE LABEL: every number below is library-typical, recalled from memory of the usual datasheets and UNVERIFIED (no datasheet was open).
Models reproduce headline behaviour only (see each docstring for what is NOT modelled). Registered into tools/parts.py (PARTS, KIND_CLASS, hooks)."""
from __future__ import annotations

import math
import re

from .eseries import parse_value

TAG = "library-typical, UNVERIFIED"
SOT23, SOT23_5, SOT23_6 = "Package_TO_SOT_SMD:SOT-23", "Package_TO_SOT_SMD:SOT-23-5", "Package_TO_SOT_SMD:SOT-23-6"

# lib -> info (same schema as parts.PARTS)
NEW_PARTS: dict[str, dict] = {
    "Device:Fuse": dict(kind="fuse", roles={"a": "1", "b": "2"}, fp="Fuse:Fuse_1206_3216Metric", tht="Fuse:Fuse_Littelfuse-LVR100"),
    "Device:D_TVS": dict(kind="tvs", roles={"a": "1", "b": "2"}, fp="Diode_SMD:D_SMA", tht="Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"),
    "Device:Thermistor_NTC": dict(kind="ntc", roles={"a": "1", "b": "2"}, fp="Resistor_SMD:R_0603_1608Metric", tht="Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal"),
    "Device:Battery": dict(kind="cell", roles={"p": "1", "n": "2"}, fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"),
    "Device:Thermocouple": dict(kind="tc", roles={"p": "1", "n": "2"}, fp="TerminalBlock:TerminalBlock_bornier-2_P5.08mm"),
    "Battery_Management:MCP73831-2-OT": dict(kind="charger", roles={"stat": "1", "vss": "2", "vbat": "3", "vdd": "4", "prog": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "Interface_USB:CH224K": dict(kind="pd", roles={"vdd": "1", "cfg2": "2", "cfg3": "3", "dp": "4", "dm": "5", "cc2": "6", "cc1": "7", "vbus": "8", "cfg1": "9", "pg": "10", "gnd": "11"},
                                 fp="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", tht="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", ic=True, padmap={"9": "8", "10": "9", "11": "9"}),
    "Amplifier_Current:INA180A1": dict(kind="csa", roles={"out": "1", "gnd": "2", "inp": "3", "inn": "4", "vcc": "5"}, fp=SOT23_5, tht=SOT23_5, ic=True),
    "Sensor_Temperature:AD8495": dict(kind="tcamp", roles={"inn": "1", "ref": "2", "vee": "3", "sense": "5", "out": "6", "vcc": "7", "inp": "8"}, fp="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
                                      tht="Package_DIP:DIP-8_W7.62mm", ic=True),
    "Power_Protection:USBLC6-2SC6": dict(kind="esd", roles={"io1": "1", "gnd": "2", "io2": "3", "io2b": "4", "vbus": "5", "io1b": "6"}, fp=SOT23_6, tht=SOT23_6),
    "Sensor:BME280": dict(kind="i2c_sensor", roles={"gnd": "1", "csb": "2", "sda": "3", "scl": "4", "sdo": "5", "vddio": "6", "gnd2": "7", "vdd": "8"},
                          fp="Package_LGA:Bosch_LGA-8_2.5x2.5mm_P0.65mm_ClockwisePinNumbering", tht="Package_LGA:Bosch_LGA-8_2.5x2.5mm_P0.65mm_ClockwisePinNumbering", ic=True),
    "Sensor_Temperature:MCP9808_MSOP": dict(kind="i2c_sensor", roles={"sda": "1", "scl": "2", "alert": "3", "gnd": "4", "a2": "5", "a1": "6", "a0": "7", "vdd": "8"},
                                            fp="Package_SO:MSOP-8_3x3mm_P0.65mm", tht="Package_SO:MSOP-8_3x3mm_P0.65mm", ic=True),
}
NEW_KIND_CLASS = {"fuse": "ic", "tvs": "diode", "ntc": "res", "cell": "ic", "tc": "ic", "charger": "ic", "pd": "ic", "csa": "ic", "tcamp": "ic", "esd": "diode", "i2c_sensor": "ic"}
NEW_IC_KINDS = {"charger", "pd", "csa", "tcamp", "i2c_sensor"}

# ---------------------------------------------------------------- tables
FUSE_RATINGS = (0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0, 15.0)
CELL_OCV = ((0.0, 3.00), (0.05, 3.40), (0.10, 3.50), (0.20, 3.62), (0.50, 3.80), (0.80, 4.00), (0.90, 4.10), (1.0, 4.20))   # Li-ion NMC rest voltage vs SoC, library-typical
CSA_GAIN = {"A1": (20, 350e3), "A2": (50, 210e3), "A3": (100, 110e3), "A4": (200, 80e3)}
K_COEF = (-0.176004136860e-1, 0.389212049750e-1, 0.185587700320e-4, -0.994575928740e-7, 0.318409457190e-9, -0.560728448890e-12,
          0.560750590590e-15, -0.320207200030e-18, 0.971511471520e-22, -0.121047212750e-25)   # NIST ITS-90 type K, 0..1372 C, mV (verified at 25/100/200/400 C against the published table)


def k_emf_mv(t: float) -> float:
    return sum(c * t ** i for i, c in enumerate(K_COEF)) + 0.1185976 * math.exp(-0.0001183432 * (t - 126.9686) ** 2)


def _k_expr(x: str) -> str:
    poly = " + ".join(f"({c:.10e})*({x})^{i}" for i, c in enumerate(K_COEF))
    return f"({poly} + 0.1185976*exp(-0.0001183432*(({x})-126.9686)^2))"


def fuse_rating(v: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m?)A", v, re.I)
    if not m:
        return 1.0
    return float(m.group(1)) * (1e-3 if m.group(2) == "m" else 1.0)


def tvs_standoff(v: str) -> float:
    m = re.search(r"(\d+)V(\d+)", v.upper())
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.search(r"(\d+(?:\.\d+)?)\s*V", v.upper()) or re.search(r"SM[A-Z]J(\d+(?:\.\d+)?)", v.upper()) or re.search(r"(\d+(?:\.\d+)?)", v)
    return float(m.group(1)) if m else 5.0


def ntc_params(v: str) -> tuple[float, float]:
    ps = v.split()
    return (parse_value(ps[0]) if ps else 10e3, float(ps[1]) if len(ps) > 1 else 3950.0)


def cell_params(p: dict) -> dict:
    v = str(p.get("value", "")).strip()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m?)Ah", v, re.I)
    cap_ah = float(m.group(1)) * (1e-3 if m.group(2).lower() == "m" else 1.0) if m else 2.0
    s = int(p.get("series", 1))
    soc = min(max(float(p.get("soc", 0.5)), 0.0), 1.0)
    voc = soc_to_v(soc)
    return dict(cap_ah=cap_ah, series=s, soc=soc, voc=voc * s, esr=float(p.get("esr_ohm", 0.08 / max(cap_ah / 2.0, 0.25))) * s)


def soc_to_v(soc: float) -> float:
    pts = CELL_OCV
    for (a, va), (b, vb) in zip(pts, pts[1:]):
        if a <= soc <= b:
            return va + (vb - va) * (soc - a) / (b - a)
    return pts[-1][1]


def tc_params(v: str) -> tuple[str, float]:
    ps = v.split()
    kind = (ps[0].upper() if ps else "K")
    if kind != "K":
        raise ValueError(f"thermocouple type {kind!r} not in the catalogue (only K); value format 'K <hot junction degC>'")
    th = 25.0
    if len(ps) > 1:
        th = float(ps[1].lower().replace("c", "").replace("°", ""))
    return kind, th


# ---------------------------------------------------------------- validation
def validate(p: dict, k: str) -> None:
    v = str(p.get("value", "")).strip()
    if k == "tc":
        tc_params(v)
    if k == "cell" and not 1 <= int(p.get("series", 1)) <= 8:
        raise ValueError(f"{p['ref']}: battery 'series' must be 1..8")
    if k == "csa" and v and v not in CSA_GAIN:
        raise ValueError(f"{p['ref']}: INA180 variant must be one of {sorted(CSA_GAIN)}")
    if k == "fuse" and v and fuse_rating(v) not in FUSE_RATINGS:
        raise ValueError(f"{p['ref']}: fuse rating {fuse_rating(v):g} A not a stock value {FUSE_RATINGS}")


# ---------------------------------------------------------------- SPICE
CHARGER_SUBCKT = f"""* MCP73831-like single-cell Li-ion linear charger: BEHAVIORAL ({TAG}). IREG = 1000 V / RPROG (PROG resistor to VSS), CV at 4.20 V, 10 % precharge below 2.8 V,
* charging only while VDD > 3.75 V and VDD > VBAT + 0.15 V. NOT modelled: 7.5 % termination, re-charge threshold, thermal regulation, timer, hysteresis. STAT low while charging.
.subckt MCP73831 stat vss vbat vdd prog
Vpg pg1 vss DC 1.0
Vsn pg1 prog DC 0
Bchg vdd vbat I = (v(vdd,vss)>3.75 && v(vdd,vss)>v(vbat,vss)+0.15) ? ((v(vbat,vss)<2.8 ? 0.1 : 1) * min(1000*i(Vsn), max(0,(4.2-v(vbat,vss))/0.02))) : 0
Iq vdd vss DC 0.5m
Bf chg vss V = (v(vdd,vss)>3.75 && v(vdd,vss)>v(vbat,vss)+0.15 && v(vbat,vss)<4.18 && i(Vsn)>1u) ? 1 : 0
Sst stat vss chg vss SWST
.model SWST SW(VT=0.5 VH=0.1 RON=100 ROFF=1e9)
.ends MCP73831"""

PD_SUBCKT = f"""* CH224K-like USB-PD sink controller: BEHAVIORAL ({TAG}). NOT modelled: PD negotiation, the CFG strap -> voltage table, DP/DM protocols. The negotiated voltage is whatever the bench source
* provides on VBUS. Iq 1.5 mA from VBUS; PG (open-collector) pulls low when 4.5 V < VBUS < 22 V.
.subckt CH224K vdd cfg2 cfg3 dp dm cc2 cc1 vbus cfg1 pg gnd
Iq vbus gnd DC 1.5m
Bpg pgf gnd V = (v(vbus,gnd)>4.5 && v(vbus,gnd)<22) ? 1 : 0
Spg pg gnd pgf gnd SWPG
.model SWPG SW(VT=0.5 VH=0.1 RON=50 ROFF=1e9)
Ccc1 cc1 gnd 10p
Ccc2 cc2 gnd 10p
.ends CH224K"""


def csa_subckt(name: str, gain: float, bw: float) -> str:
    c = 1.0 / (2 * math.pi * bw * 10.0)
    return f"""* {name}: current-shunt amplifier, gain {gain:g} V/V, BW {bw:g} Hz, input offset 100 uV, output clamp 5 mV .. VCC-0.05 V: BEHAVIORAL ({TAG}). NOT modelled: CMRR, input bias, gain error, noise.
.subckt {name} out gnd inp inn vcc
Bd d gnd V = max(0.005, min(v(vcc,gnd)-0.05, {gain:g}*(v(inp,inn)+100u)))
Ro d out 10
Co out gnd {c:g}
Iq vcc gnd DC 260u
.ends {name}"""


TCAMP_SUBCKT = f"""* AD8495-like thermocouple amplifier with cold-junction compensation: BEHAVIORAL ({TAG}). Vout = 122.4*(V+IN - V-IN) + V(REF) + 5 mV/degC * T_board
* (T_board = ngspice 'temper', the circuit temperature: the on-chip junction sensor assumed isothermal with the thermocouple terminals). Output clamp VEE+0.05 .. VCC-0.25 V.
* NOT modelled: initial offset/gain error (datasheet total error is several tenths to ~3 degC, UNVERIFIED), input bias current, noise, type-K nonlinearity beyond the thermocouple source.
.subckt AD8495 inn ref vee nc sense out vcc inp
Bd d vee V = max(0.05, min(v(vcc,vee)-0.25, 122.4*(v(inp,inn)) + v(ref,vee) + 5m*temper))
Ro d out 0.5
Iq vcc vee DC 180u
Rs sense out 1e9
Rbp inp vee 1e9
Rbn inn vee 1e9
.ends AD8495"""


def spice(k: str, p: dict, n, S, sens, models: dict[str, str], ro: dict) -> list[str] | None:
    """-> SPICE lines (n(role) gives the node; S(role) the sensed-supply node)"""
    r, v = p["ref"], str(p.get("value", "")).strip()
    if k == "fuse":
        return [f"R_{r} {n('a')} {n('b')} {0.15 / fuse_rating(v):g} ; fuse cold resistance ~0.15 V / rating ({TAG})"]
    if k == "tvs":
        vwm = tvs_standoff(v)
        vbr = vwm * 1.11
        models[f"DTVS_{r}"] = f".model DTVS_{r} D(IS=1e-12 N=1.0 RS=0.3 BV={vbr:.4g} IBV=1m CJO=100p) ; bidirectional TVS standoff {vwm:g} V, breakdown ~{vbr:.3g} V @1 mA ({TAG})"
        return [f"D_{r}_1 {n('a')} {r}_m DTVS_{r}", f"D_{r}_2 {n('b')} {r}_m DTVS_{r}"]
    if k == "ntc":
        r0, b = ntc_params(v)
        return [f"R_{r} {n('a')} {n('b')} r='{r0:g}*exp({b:g}*(1/(temper+273.15)-1/298.15))' ; NTC beta model R25={r0:g} B={b:g} ({TAG})"]
    if k == "cell":
        cp = cell_params(p)
        base = [f"V_{r}_s {n('p')} {r}_a DC 0 ; series current sense (+ into the pack = charging)"]
        if p.get("dynamic"):    # state of charge integrated from the terminal current: C = Ah*3600 F, V(soc) = state of charge 0..1 (fast-forward the time axis in .tran as needed)
            pts = ",".join(f"{a:g},{b * cp['series']:.4g}" for a, b in CELL_OCV)
            ah = cp["cap_ah"]
            return base + [f"B_{r} {r}_a {r}_m V = pwl(v({r}_soc), {pts}) ; Li-ion OCV(SoC) x{cp['series']}S ({TAG})",
                           f"R_{r}_esr {r}_m {n('n')} {cp['esr']:.4g} ; ESR ({TAG})",
                           f"F_{r} 0 {r}_soc V_{r}_s 1", f"C_{r}_soc {r}_soc 0 {ah * 3600:g} IC={cp['soc']:g}", f"R_{r}_soc {r}_soc {r}_s0 1e9", f"V_{r}_s0 {r}_s0 0 DC {cp['soc']:g} ; weak tie so the DC operating point starts at the initial SoC", f".ic v({r}_soc)={cp['soc']:g}"]
        return base + [f"V_{r} {r}_a {r}_m DC {cp['voc']:.5g} ; Li-ion OCV at SoC {cp['soc']:g} x{cp['series']}S (fixed SoC, {TAG})",
                       f"R_{r}_esr {r}_m {n('n')} {cp['esr']:.4g} ; ESR ({TAG})"]
    if k == "tc":
        _, th = tc_params(v)
        return [f"B_{r} {n('p')} {n('n')} V = 1m*({_k_expr(f'{th:g}')} - {_k_expr('temper')}) ; type K, hot junction {th:g} C, cold junction = circuit temp (NIST ITS-90 polynomial)"]
    if k == "charger":
        models["MCP73831"] = CHARGER_SUBCKT
        return [f"X_{r} {n('stat')} {n('vss')} {n('vbat')} {S('vdd')} {n('prog')} MCP73831"] + sens("vdd")
    if k == "pd":
        models["CH224K"] = PD_SUBCKT
        return [f"X_{r} {n('vdd')} {n('cfg2')} {n('cfg3')} {n('dp')} {n('dm')} {n('cc2')} {n('cc1')} {n('vbus')} {n('cfg1')} {n('pg')} {n('gnd')} CH224K"]
    if k == "csa":
        key = v or "A1"
        g, bw = CSA_GAIN[key]
        nm = f"INA180{key}"
        models[nm] = csa_subckt(nm, g, bw)
        return [f"X_{r} {S('out')} {n('gnd')} {n('inp')} {n('inn')} {S('vcc')} {nm}"] + sens("vcc") + sens("out")
    if k == "tcamp":
        models["AD8495"] = TCAMP_SUBCKT
        return [f"X_{r} {n('inn')} {n('ref')} {n('vee')} NC_{r}_4 {n('sense')} {S('out')} {S('vcc')} {n('inp')} AD8495"] + sens("vcc") + sens("out")
    if k == "esd":
        models["DESD"] = ".model DESD D(IS=1e-12 N=1.0 RS=0.5 CJO=1.7p BV=100) ; steering diode"
        models["DESDZ"] = f".model DESDZ D(IS=1e-12 N=1.0 RS=0.7 CJO=2p BV=6 IBV=1m) ; rail clamp ({TAG})"
        out = [f"R_{r}_t1 {n('io1')} {n('io1b')} 1m", f"R_{r}_t2 {n('io2')} {n('io2b')} 1m"]
        for io in ("io1", "io2"):
            out += [f"D_{r}_{io}_l {n('gnd')} {n(io)} DESD", f"D_{r}_{io}_h {n(io)} {n('vbus')} DESD"]
        out.append(f"D_{r}_z {n('gnd')} {n('vbus')} DESDZ")
        return out
    if k == "i2c_sensor":
        vdd = n("vdd")
        gnd = n("gnd")
        idd = 3.6e-6 if "csb" in ro else 200e-6
        out = [f"R_{r}_idd {vdd} {gnd} {3.3 / idd:g} ; supply current ~{idd * 1e6:g} uA ({TAG})"]
        for role in ("sda", "scl"):
            out.append(f"C_{r}_{role} {n(role)} {gnd} 5p")
        return out
    return None


# ---------------------------------------------------------------- ratings
def stresses(k: str, p: dict, ctx) -> list:
    """ctx: SimpleNamespace(ref, ro, vv, vn, isn, V, P, pk, ta, Stress, np, val)"""
    S, ref, vv, vn, P, pk, np = ctx.Stress, ctx.ref, ctx.vv, ctx.vn, ctx.P, ctx.pk, ctx.np
    v = ctx.val
    out = []
    if k == "fuse":
        rate = fuse_rating(v)
        i = (vv("a") - vv("b")) / (0.15 / rate)
        if getattr(ctx, "branch", None) is not None:
            ctx.branch[ctx.ref] = max(ctx.branch.get(ctx.ref, 0.0), math.sqrt(P(i * i)))
        out.append(S(ref, "ic", "fuse current A (<= 75 % of rating rule)", math.sqrt(P(i * i)), 0.75 * rate))
    elif k == "tvs":
        vwm = tvs_standoff(v)
        out.append(S(ref, "diode", "TVS voltage V (must stay below standoff or it conducts)", pk(vv("a") - vv("b")), vwm))
    elif k == "ntc":
        r0, b = ntc_params(v)
        d = vv("a") - vv("b")
        out.append(S(ref, "res", "power W (self-heating)", P(d * d) / r0, 0.1))
    elif k == "cell":
        cp = cell_params(p)
        vb = vv("p") - vv("n")
        i = ctx.V(f"i(v_{ref.lower()}_s)")         # SPICE: positive = into the + terminal = charging
        out += [S(ref, "ic", "cell voltage V (max 4.25 V per cell)", float(vb.max()), 4.25 * cp["series"]),
                S(ref, "ic", "charge current A (<= 1C)", max(float(i.max()), 0.0), cp["cap_ah"]),
                S(ref, "ic", "discharge current A (<= 1C continuous, library-typical)", max(float((-i).max()), 0.0), cp["cap_ah"]),
                S(ref, "ic", "analog input: under-voltage shortfall below 2.8 V per cell", max(0.0, 2.8 * cp["series"] - float(vb.min())), 0.05)]
    elif k == "tc":
        pass
    elif k == "charger":
        out.append(S(ref, "ic", "supply voltage V", pk(vv("vdd") - vv("vss")), 7.0))
        vd, vb = vv("vdd") - vv("vss"), vv("vbat") - vv("vss")
        out.append(S(ref, "ic", "analog input: VBAT above 4.5 V", max(0.0, float(vb.max()) - 4.5), 0.05))
    elif k == "pd":
        out.append(S(ref, "ic", "VBUS voltage V", pk(vv("vbus") - vv("gnd")), 24.0))
    elif k == "csa":
        out += [S(ref, "ic", "supply voltage V", pk(vv("vcc") - vv("gnd")), 5.5),
                S(ref, "ic", "input common-mode V", pk(vv("inp")), 26.0)]
    elif k == "tcamp":
        out += [S(ref, "ic", "supply voltage V", pk(vv("vcc") - vv("vee")), 36.0)]
    elif k == "esd":
        out.append(S(ref, "diode", "VBUS rail V", pk(vv("vbus") - vv("gnd")), 5.25))
    elif k == "i2c_sensor":
        vdd = vv("vdd") - vv("gnd")
        vmax = 4.25 if "csb" in ctx.ro else 6.0
        out.append(S(ref, "ic", "supply voltage V", pk(vdd), vmax))
        lim = 0.3
        for role in ("sda", "scl"):
            out.append(S(ref, "ic", f"analog input above VDD ({role.upper()} pin, +0.3 V)", max(0.0, float((vv(role) - vdd).max())), lim))
    return out


# ---------------------------------------------------------------- pin-check families (appended to pincheck.FAMILIES)
def pin_families(R) -> dict[str, dict]:
    conn, cap, pullup, vabs, vrec, res_to_gnd = R["conn"], R["cap"], R["pullup"], R["vabs"], R["vrec"], R["res_to_gnd"]
    F: dict[str, dict] = {}
    F["MCP73831"] = dict(lib="Battery_Management:MCP73831-2-OT", name="MCP73831", pins={"stat": "STAT", "vss": "VSS", "vbat": "VBAT", "vdd": "VDD", "prog": "PROG"},
                         rules=[conn("vdd"), conn("vss"), conn("vbat"), conn("prog", "error", "PROG needs a resistor to VSS: IREG = 1000 V / RPROG (open PROG = no charge current)"),
                                res_to_gnd("prog", "error", "PROG resistor to VSS sets the fast-charge current (2 k..10 k = 500..100 mA)"),
                                cap("vdd", 4.7e-6, "warn", "about 4.7 uF (min 1 uF) input capacitor at VDD"), cap("vbat", 4.7e-6, "warn", "about 4.7 uF output capacitor at VBAT (stability with the cell)"),
                                vabs("vdd", 7.0, "abs-max supply"), vrec("vdd", 3.75, 6.0, "operating input range")])
    F["CH224K"] = dict(lib="Interface_USB:CH224K", name="CH224K", pins={"vdd": "VDD", "cfg2": "CFG2", "cfg3": "CFG3", "dp": "DP", "dm": "DM", "cc2": "CC2", "cc1": "CC1", "vbus": "VBUS", "cfg1": "CFG1", "pg": "PG", "gnd": "GND"},
                       rules=[conn("vbus"), conn("gnd"), conn("cc1", "error", "CC1 must go to the Type-C receptacle CC1 or the sink never negotiates"), conn("cc2", "error", "CC2 must go to the Type-C receptacle CC2"),
                              conn("cfg1", "warn", "the CFG strap pins select the requested voltage: set them deliberately (strap table not verified here)"),
                              cap("vdd", 0.9e-6, "warn", "about 1 uF on VDD (internal LDO output; verify on the datasheet)"), vabs("vbus", 24.0, "abs-max VBUS (UNVERIFIED)")])
    for key, (g, _bw) in __import__("oresme.tools.parts_ext", fromlist=["CSA_GAIN"]).CSA_GAIN.items():
        F[f"INA180{key}"] = dict(lib="Amplifier_Current:INA180A1", value=key, name=f"INA180{key}", pins={"out": "OUT", "gnd": "GND", "inp": "IN+", "inn": "IN-", "vcc": "V+"},
                                 rules=[conn("inp"), conn("inn"), conn("vcc"), conn("gnd"), conn("out", "warn", "output unused"), cap("vcc", 50e-9, "warn", "0.1 uF decoupling at V+"), vabs("vcc", 6.0, "abs-max supply (UNVERIFIED)"),
                                        vrec("vcc", 2.7, 5.5, "operating supply")])
    F["INA180"] = dict(F["INA180A1"], value=None, name="INA180") if "INA180A1" in F else {}
    F["AD8495"] = dict(lib="Sensor_Temperature:AD8495", name="AD8495", pins={"inn": "-IN", "ref": "REF", "vee": "-Vs", "sense": "SENSE", "out": "OUT", "vcc": "+Vs", "inp": "+IN"},
                       rules=[conn("inp", "error", "thermocouple input must be wired"), conn("inn", "error", "thermocouple input must be wired"), conn("ref", "error", "REF must be tied to ground (or the output reference), never left floating"),
                              conn("sense", "error", "SENSE must be tied to OUT (it is the feedback node)"), conn("vcc"), conn("vee"), conn("out"),
                              ("same", "sense", "out", "error", "SENSE and OUT must be on the same net"),
                              ("bias", "inn", "warn", "an ungrounded thermocouple needs a DC common-mode/bias return: ground the junction, or tie -IN to GND through a resistor small enough that input-bias-current x R is negligible (check the datasheet bias current); otherwise the pair floats to a rail"),
                              cap("vcc", 50e-9, "warn", "0.1 uF decoupling at +Vs"), vabs("vcc", 36.0, "abs-max total supply (UNVERIFIED)")])
    F["USBLC6"] = dict(lib="Power_Protection:USBLC6-2SC6", name="USBLC6-2SC6", pins={"io1": "I/O1", "gnd": "GND", "io2": "I/O2", "io2b": "I/O2", "vbus": "VBUS", "io1b": "I/O1"},
                       rules=[conn("gnd"), conn("vbus", "warn", "the rail pin is the steering/clamp reference: connect it to VBUS or the supply rail"), vabs("vbus", 5.5, "stand-off 5.25 V (UNVERIFIED): not for 9/12/20 V rails")])
    F["BME280"] = dict(lib="Sensor:BME280", name="BME280", pins={"gnd": "GND", "csb": "CSB", "sda": "SDI/SDA", "scl": "SCK/SCL", "sdo": "SDO", "vddio": "VDDIO", "gnd2": "GND", "vdd": "VDD"},
                       rules=[conn("vdd"), conn("vddio"), conn("gnd"), conn("csb", "error", "CSB high selects I2C; never leave it floating"), conn("sdo", "error", "SDO sets the I2C address LSB: tie high or low"),
                              cap("vdd", 50e-9, "warn", "100 nF decoupling at VDD/VDDIO"), pullup("sda", "warn", "I2C SDA needs a pull-up to VDDIO"), pullup("scl", "warn", "I2C SCL needs a pull-up to VDDIO"),
                              vabs("vdd", 4.25, "abs-max supply (UNVERIFIED): a 5 V rail destroys it"), vrec("vdd", 1.71, 3.6, "operating supply 1.71-3.6 V")])
    F["MCP9808"] = dict(lib="Sensor_Temperature:MCP9808_MSOP", name="MCP9808", pins={"sda": "SDA", "scl": "SCL", "alert": "ALERT", "gnd": "GND", "a2": "A2", "a1": "A1", "a0": "A0", "vdd": "VDD"},
                        rules=[conn("vdd"), conn("gnd"), conn("a0", "error", "address pins must be tied high or low"), conn("a1", "error", "address pins must be tied high or low"), conn("a2", "error", "address pins must be tied high or low"),
                               cap("vdd", 50e-9, "warn", "0.1 uF decoupling at VDD"), pullup("sda", "warn", "I2C SDA needs a pull-up"), pullup("scl", "warn", "I2C SCL needs a pull-up"),
                               pullup("alert", "warn", "ALERT is open-drain: needs a pull-up if used"), vrec("vdd", 2.7, 5.5, "operating supply")])
    return {k: v for k, v in F.items() if v}
