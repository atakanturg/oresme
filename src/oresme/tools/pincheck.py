"""Datasheet-style PIN / CONSTRAINT checker for the circuit DSL (the parts in tools/parts.py).

For each covered part family this module encodes (a) pin functions, (b) absolute-maximum and recommended-operating voltages, (c) REQUIRED external
parts / pin handling (decoupling or bulk capacitors, pull-ups, enable/reset pin handling, program resistors, flyback and catch diodes, series
resistors, load capacitors) and checks the netlist against them, with a specific message per violation.

EVIDENCE LABEL (read this): NO datasheet was open while this table was written. Pin roles/numbers come from the catalogue (tools/parts.py); abs-max
and operating-voltage numbers that exist in the catalogue tables (REGS, CONVERTERS, MOSFETS, OPAMPS, COMPARATORS, DIODES) are reused from there (themselves
datasheet-typical, assumed); every other number (capacitor minimums, operating ranges, supply limits of the logic/ADC/DAC/H-bridge/555) is
LIBRARY-TYPICAL, recalled from memory of the usual datasheets and UNVERIFIED. They are design-review heuristics, not a substitute for reading the
datasheet; a clean result does not mean the circuit is correct. ERRORS are structural facts (a floating CMOS input, a missing catch diode, a rail above the
abs-max in the table); WARNINGS are recommendations. Voltage rules only run when the rail voltage is known from a DC source in the circuit/fixture; otherwise
they are counted as SKIPPED (reported, never assumed to pass)."""
from __future__ import annotations

import re

from . import parts as cat
from .eseries import parse_value

TAG = "library-typical, UNVERIFIED"
GROUND = {"GND", "0"}
CAPS = {"Device:C", "Device:C_Polarized"}
DIODE_LIBS = {"Device:D", "Device:D_Schottky"}


# ---------------------------------------------------------------- rule vocabulary (tuples; evaluated by _eval)
def conn(role, sev="error", why=""):              return ("conn", role, sev, why)                      # noqa: E704  pin must be wired to something
def cap(role, min_f, sev="warn", why=""):         return ("cap", role, min_f, sev, why)                # noqa: E704  capacitance from the pin's net to ground
def res_between(a, b, sev="error", why=""):       return ("resab", a, b, sev, why)                     # noqa: E704  a resistor between two pins' nets
def res_to_gnd(role, sev="warn", why=""):         return ("resgnd", role, sev, why)                    # noqa: E704
def pullup(role, sev="error", why=""):            return ("pullup", role, sev, why)                    # noqa: E704  resistor from the pin's net to a positive supply net
def vabs(role, hi, why="", ref="gnd"):            return ("v", role, None, hi, "abs", ref, why)       # noqa: E704  abs-max: V(pin)-V(ref) <= hi
def vrec(role, lo, hi, why="", ref="gnd"):        return ("v", role, lo, hi, "rec", ref, why)         # noqa: E704  recommended operating range
def vdiff(a, b, hi, kind="abs", why=""):          return ("vd", a, b, hi, kind, why)                   # noqa: E704  V(a)-V(b) <= hi
def diode_across(a, b, kind, sev="error", why=""): return ("dio", a, b, kind, sev, why)               # noqa: E704  diode a->b (anode on `a`) or reverse ('flyback' across)
def ind_on(role, sev="error", why=""):            return ("ind", role, sev, why)                       # noqa: E704  an inductor on the pin's net
def load_caps(sev="warn", why=""):                return ("xtal", sev, why)                            # noqa: E704


def _logic(name, ins, extra=()):
    rules = [conn("gnd"), conn("vcc"), *[conn(i, "error", "unused CMOS input must be tied to VCC or GND (a floating input oscillates and draws current)") for i in ins],
             cap("vcc", 50e-9, "warn", "0.1 uF decoupling at the supply pin"), vabs("vcc", 6.5, "abs-max supply"), vrec("vcc", 1.65, 5.5, "recommended supply range"), *extra]
    return rules


# family -> match(lib, value) + display name + {role: function} + rules. Tables reused from the catalogue are marked (cat).
def _fam() -> dict[str, dict]:
    F: dict[str, dict] = {}
    F["ne555"] = dict(lib="Timer:NE555P", name="NE555", pins={"gnd": "GND", "trig": "TRIGGER", "out": "OUTPUT", "rst": "RESET (active low)", "cont": "CONTROL VOLTAGE", "thr": "THRESHOLD", "dis": "DISCHARGE", "vcc": "VCC"},
                      rules=[conn("gnd"), conn("vcc"), conn("trig"), conn("thr"), conn("rst", "error", "RESET floating makes the timer reset randomly; tie to VCC if unused"),
                             cap("cont", 5e-9, "warn", "10 nF from CONTROL to GND is the usual noise bypass when the pin is unused"), cap("vcc", 50e-9, "warn", "0.1 uF decoupling at VCC (555 draws large current spikes on output transitions)"),
                             vabs("vcc", 18.0, "abs-max supply (bipolar NE555)"), vrec("vcc", 4.5, 16.0, "recommended supply range")])
    for k in ("L7805", "L7809", "L7812"):
        v = cat.REGS[k]
        F[k] = dict(lib="Regulator_Linear:L7805", value=k, name=k, pins={"in": "INPUT", "gnd": "GND", "out": "OUTPUT"},
                    rules=[conn("in"), conn("gnd"), conn("out"), cap("in", 0.33e-6, "warn", "0.33 uF input capacitor close to the regulator (datasheet figure value, when far from the supply filter)"),
                           cap("out", 0.1e-6, "warn", "0.1 uF output capacitor for stability/transients"), vabs("in", v["vinmax"], "abs-max input (cat)"),
                           vrec("in", v["vset"] + v["vdo0"], v["vinmax"], "needs Vin >= Vout + dropout (cat)")])
    v = cat.REGS["LM317"]
    F["LM317"] = dict(lib="Regulator_Linear:LM317_TO-220", name="LM317", pins={"adj": "ADJUST", "out": "OUTPUT", "in": "INPUT"},
                      rules=[conn("in"), conn("out"), conn("adj", "error", "ADJ must be set by the divider; a floating ADJ pin gives an undefined output"),
                             res_between("out", "adj", "error", "program resistor R1 (about 120-240 ohm typical) from OUT to ADJ sets the 1.25 V reference current"),
                             cap("in", 0.1e-6, "warn", "0.1 uF input bypass if the regulator is far from the supply filter"), cap("out", 1e-6, "warn", "1 uF output capacitor recommended for stability"),
                             vabs("in", v["vinmax"], "abs-max input-output differential (cat)")])
    v = cat.REGS["AMS1117-3.3"]
    F["AMS1117-3.3"] = dict(lib="Regulator_Linear:AMS1117-3.3", name="AMS1117-3.3", pins={"gnd": "GND/ADJ", "out": "OUTPUT", "in": "INPUT"},
                            rules=[conn("in"), conn("out"), conn("gnd"), cap("out", 10e-6, "warn", "1117-type LDOs need an output capacitor (about 22 uF tantalum typical) for stability"),
                                   cap("in", 10e-6, "warn", "about 10 uF input capacitor typical"), vabs("in", v["vinmax"], "abs-max input (cat)"),
                                   vrec("in", v["vset"] + v["vdo0"], v["vinmax"], "needs Vin >= Vout + dropout (cat)")])
    for k, lib in (("MIC5219-3.3", "Regulator_Linear:MIC5219-3.3YM5"), ("LP2985-3.3", "Regulator_Linear:LP2985-3.3")):
        v = cat.REGS[k]
        F[k] = dict(lib=lib, name=k, pins={"in": "INPUT", "gnd": "GND", "en": "ENABLE", "out": "OUTPUT"},
                    rules=[conn("in"), conn("gnd"), conn("out"), conn("en", "error", "ENABLE must be driven or tied to IN; never left floating"),
                           cap("out", 2.2e-6, "warn", "about 2.2 uF output capacitor typical for stability"), cap("in", 1e-6, "warn", "about 1 uF input capacitor typical"),
                           vabs("in", v["vinmax"], "abs-max input (cat)")])
    v = cat.CONVERTERS["LM2596S-ADJ"]
    F["LM2596"] = dict(lib="Regulator_Switching:LM2596S-ADJ", name="LM2596-ADJ", pins={"in": "VIN", "sw": "OUTPUT (switch)", "gnd": "GND", "fb": "FEEDBACK", "en": "ON/OFF"},
                       rules=[conn("in"), conn("gnd"), conn("sw"), conn("fb", "error", "feedback must come from the output divider"),
                              diode_across("gnd", "sw", "catch", "error", "buck needs a catch (freewheel) Schottky diode from GND (anode) to SW (cathode)"),
                              ind_on("sw", "error", "buck needs the output inductor on the SW pin"),
                              cap("in", 100e-6, "warn", "about 100 uF (or more) low-ESR input capacitor close to VIN is typical"),
                              conn("en", "warn", "ON/OFF pin: connect it deliberately (check the polarity of the real part: this check does not model it)"),
                              vabs("in", v["vinmax"], "abs-max input (cat)"), vrec("in", v["vinmin"], v["vinmax"], "operating input range (cat)")])
    v = cat.CONVERTERS["MT3608"]
    F["MT3608"] = dict(lib="Regulator_Switching:MT3608", name="MT3608", pins={"sw": "SW", "gnd": "GND", "fb": "FB", "en": "EN", "in": "IN"},
                       rules=[conn("in"), conn("gnd"), conn("sw"), conn("fb", "error", "feedback must come from the output divider"), conn("en", "error", "EN must be tied high or driven; never left floating"),
                              ind_on("sw", "error", "boost needs the inductor between IN and SW"), diode_across("sw", "out", "boost", "error", "boost needs a Schottky diode from SW (anode) to the output"),
                              cap("in", 4.7e-6, "warn", "about 4.7-22 uF input capacitor typical"), vabs("in", v["vinmax"], "abs-max input (cat)"),
                              vrec("in", v["vinmin"], v["vinmax"], "operating input range (cat)")])
    for g, lib in (("and", "74LVC1G08"), ("nand", "74LVC1G00"), ("or", "74LVC1G32"), ("xor", "74LVC1G86")):
        F[lib] = dict(lib=f"74xGxx:{lib}", name=lib, pins={"a": "A", "b": "B", "gnd": "GND", "y": "Y", "vcc": "VCC"}, rules=_logic(lib, ("a", "b")))
    F["74LVC1G04"] = dict(lib="74xGxx:74LVC1G04", name="74LVC1G04", pins={"a": "A", "gnd": "GND", "y": "Y", "vcc": "VCC"}, rules=_logic("74LVC1G04", ("a",)))
    F["74LVC1G79"] = dict(lib="74xGxx:74LVC1G79", name="74LVC1G79", pins={"d": "D", "clk": "CLK", "gnd": "GND", "q": "Q", "vcc": "VCC"}, rules=_logic("74LVC1G79", ("d", "clk")))
    F["MCP3201"] = dict(lib="Analog_ADC:MCP3201", name="MCP3201", pins={"vref": "VREF", "inp": "IN+", "inn": "IN-", "vss": "VSS", "cs": "CS/SHDN", "dout": "DOUT", "clk": "CLK", "vdd": "VDD"},
                        rules=[conn("vdd"), conn("vss"), conn("vref"), conn("inp"), conn("inn", "error", "IN- must be tied to ground or the signal return"), conn("cs", "error", "CS/SHDN must be driven (floating = random conversions/shutdown)"),
                               conn("clk"), cap("vdd", 50e-9, "warn", "0.1 uF decoupling at VDD"), cap("vref", 0.5e-6, "warn", "about 1 uF reference bypass is typical"),
                               vabs("vdd", 7.0, "abs-max supply"), vrec("vdd", 2.7, 5.5, "recommended supply range")])
    F["MCP4725"] = dict(lib="Analog_DAC:MCP4725xxx-xCH", name="MCP4725", pins={"out": "VOUT", "vss": "VSS", "vdd": "VDD", "sda": "SDA", "scl": "SCL", "a0": "A0"},
                        rules=[conn("vdd"), conn("vss"), conn("a0", "error", "address pin A0 must be tied high or low"), pullup("sda", "warn", "I2C SDA needs a pull-up resistor (2.2-10 kohm typical)"),
                               pullup("scl", "warn", "I2C SCL needs a pull-up resistor (2.2-10 kohm typical)"), cap("vdd", 50e-9, "warn", "0.1 uF decoupling at VDD"),
                               vabs("vdd", 6.5, "abs-max supply"), vrec("vdd", 2.7, 5.5, "recommended supply range")])
    F["DRV8871"] = dict(lib="Driver_Motor:DRV8871DDA", name="DRV8871", pins={"gnd": "GND", "in2": "IN2", "in1": "IN1", "ilim": "ILIM", "vm": "VM", "out1": "OUT1", "out2": "OUT2"},
                        rules=[conn("gnd"), conn("vm"), conn("out1"), conn("out2"), conn("in1", "error", "logic inputs must be driven (floating = random direction)"), conn("in2", "error", "logic inputs must be driven (floating = random direction)"),
                               res_to_gnd("ilim", "warn", "ILIM needs a resistor to GND that sets the current limit (this check does not verify the value)"),
                               cap("vm", 10e-6, "warn", "about 10 uF local bulk capacitor on VM (plus 0.1 uF) typical"), vabs("vm", 45.0, "abs-max motor supply"), vrec("vm", 6.5, 45.0, "recommended motor supply")])
    for k, v in cat.OPAMPS.items():
        F[k] = dict(lib="Simulation_SPICE:OPAMP", value=k, name=k, pins={"inp": "IN+", "inn": "IN-", "vcc": "V+", "vee": "V-", "out": "OUT"},
                    rules=[conn("inp", "error", "op-amp inputs must never float"), conn("inn", "error", "op-amp inputs must never float"), conn("vcc"), conn("vee"), conn("out", "warn", "output unused"),
                           cap("vcc", 50e-9, "warn", "0.1 uF decoupling at V+"), vdiff("vcc", "vee", v["vmax"], "abs", "abs-max total supply (cat)")])
    for k, v in cat.COMPARATORS.items():
        rules = [conn("inp", "error", "comparator inputs must never float"), conn("inn", "error", "comparator inputs must never float"), conn("vcc"), conn("vee"),
                 cap("vcc", 50e-9, "warn", "0.1 uF decoupling at V+"), vdiff("vcc", "vee", v["vmax"], "abs", "abs-max total supply (cat)")]
        if v["oc"]:
            rules.append(pullup("out", "error", "open-collector output: a pull-up resistor to a positive rail is required to get a logic high"))
        F[k] = dict(lib="Simulation_SPICE:OPAMP", value=k, name=k, pins={"inp": "IN+", "inn": "IN-", "vcc": "V+", "vee": "V-", "out": "OUT"}, rules=rules)
    for k, v in cat.MOSFETS.items():
        lib = next((l for l, d in cat.MOS_DEFAULT.items() if d == k), None)
        if lib is None:
            continue
        F[k] = dict(lib=lib, value=k, name=k, pins={"g": "GATE", "d": "DRAIN", "s": "SOURCE"},
                    rules=[conn("g", "error", "MOSFET gate must be driven or pulled; a floating gate leaves the device partly on"), conn("d"), conn("s"),
                           vdiff("g", "s", v["vgs"], "abs", "abs-max |Vgs| (cat)"), vdiff("s", "g", v["vgs"], "abs", "abs-max |Vgs| (cat)"),
                           vdiff("d", "s", v["vds"], "abs", "abs-max |Vds| (cat)"), vdiff("s", "d", v["vds"], "abs", "abs-max |Vds| (cat)")])
    F["relay"] = dict(lib="Relay:Relay_SPDT", name="SPDT relay", pins={"c1": "COIL A1", "c2": "COIL A2", "com": "COM", "nc": "NC", "no": "NO"},
                      rules=[conn("c1"), conn("c2"), diode_across("c1", "c2", "flyback", "error", "a coil needs a flyback diode across it (the switching device dies from the inductive spike)")])
    F["xtal"] = dict(lib="Device:Crystal", name="crystal", pins={"a": "XTAL A", "b": "XTAL B"}, rules=[conn("a"), conn("b"), load_caps("warn", "a crystal oscillator needs a load capacitor (about 12-22 pF typical) from each pin to GND")])
    pico = cat.MCU_BOARDS["PICO"]
    F["PICO"] = dict(lib="Connector_Generic:Conn_02x20_Odd_Even", value="PICO", name="Raspberry Pi Pico", pins={}, board=pico, rules=[("pico",)])
    return F


FAMILIES = _fam()
from . import parts_ext as _px  # noqa: E402  (circ1: protection/sensing/charging/sensor part families)
FAMILIES.update(_px.pin_families(dict(conn=conn, cap=cap, pullup=pullup, vabs=vabs, vrec=vrec, res_to_gnd=res_to_gnd)))
COVERED = sorted({f["name"] for f in FAMILIES.values()} | {"LED", "diodes (1N4148/1N4007/1N5819/SS34/BAT54)", "electrolytic/ceramic caps (reverse polarity, rating)"})


def _family(p: dict) -> dict | None:
    lib, val = p["lib"], str(p.get("value", "")).strip()
    if lib == "Simulation_SPICE:OPAMP":
        return FAMILIES.get(val) or None
    if lib in cat.REG_DEFAULT:
        k = cat.variant_key(p)
        return FAMILIES.get(k) or (FAMILIES["L7805"] if re.fullmatch(r"L78\d\d", k) else None)
    if lib in cat.MOS_DEFAULT:
        return FAMILIES.get(cat.variant_key(p))
    for f in FAMILIES.values():
        if f["lib"] == lib and f.get("value") in (None, val):
            return f
    return None


# ---------------------------------------------------------------- netlist model
class _Model:
    def __init__(self, parts, nets, fixture=None, power_flags=(), no_connect=()):
        fp, fn = ((fixture or {}).get("parts", []), (fixture or {}).get("nets", {}))
        self.parts = {p["ref"]: p for p in list(parts) + [q for q in fp if q["ref"] not in {x["ref"] for x in parts}]}
        merged: dict[str, list[str]] = {}
        for src in (nets, fn):
            for n, pins in src.items():
                merged.setdefault(n, [])
                merged[n] += [x for x in pins if x not in merged[n]]
        self.nets = merged
        self.pin_net = {pr: n for n, pins in merged.items() for pr in pins}
        self.flags = set(power_flags) | set((fixture or {}).get("power_flags", []))
        self.nc = set(no_connect)
        self.rails = self._rails()

    def net(self, ref, pin):
        return self.pin_net.get(f"{ref}.{pin}")

    def is_gnd(self, n):
        return n in GROUND

    def _rails(self) -> dict[str, float]:
        known = {g: 0.0 for g in GROUND}
        srcs = []
        for p in self.parts.values():
            if p["lib"] == "Simulation_SPICE:VDC":
                v = str(p.get("value", "")).strip()
                m = re.match(r"^(-?[0-9.]+[a-zA-Z]*)$", v) or re.match(r"^SIN\(\s*(-?[0-9.]+[a-zA-Z]*)", v)
                try:
                    dc = parse_value(m.group(1)) if m else None
                except ValueError:
                    dc = None
                if dc is not None:
                    srcs.append((self.net(p["ref"], "1"), self.net(p["ref"], "2"), dc))
        for _ in range(len(srcs) + 1):
            for a, b, v in srcs:
                if a is None or b is None:
                    continue
                if b in known and a not in known:
                    known[a] = known[b] + v
                elif a in known and b not in known:
                    known[b] = known[a] - v
        return known

    def v(self, net):
        return self.rails.get(net) if net is not None else None

    def on_net(self, net, libs=None):
        out = []
        for pr in self.nets.get(net, []):
            ref, _, num = pr.partition(".")
            q = self.parts.get(ref)
            if q and (libs is None or q["lib"] in libs):
                out.append((q, num))
        return out

    def two_pin_between(self, na, nb, libs):
        out = []
        for q, num in self.on_net(na, libs):
            other = self.net(q["ref"], "2" if num == "1" else "1")
            if other == nb:
                out.append(q)
        return out

    def supply_nets(self):
        s = {n for n, v in self.rails.items() if v > 0.5} | self.flags
        for p in self.parts.values():
            info = cat.PARTS.get(p["lib"]) or {}
            vcc = (info.get("roles") or {}).get("vcc") or (info.get("roles") or {}).get("vdd")
            if vcc and self.net(p["ref"], vcc):
                s.add(self.net(p["ref"], vcc))
        return s - GROUND


def _farads(q) -> float:
    try:
        return parse_value(str(q.get("value", "0")) or "0")
    except ValueError:
        return 0.0


class Finding:
    def __init__(self, sev, ref, part, rule, msg):
        self.sev, self.ref, self.part, self.rule, self.msg = sev, ref, part, rule, msg

    def text(self):
        return f"[{self.sev.upper()}] {self.ref} ({self.part}): {self.msg} ({TAG})"


def _eval(m: _Model, p: dict, fam: dict, rule: tuple, out: list[Finding], stats: dict) -> None:
    ref, name = p["ref"], fam["name"]
    roles = (cat.PARTS.get(p["lib"]) or {}).get("roles", {})
    pins = fam["pins"]

    def pin(role):
        return roles.get(role)

    def where(role):
        return f"pin {pin(role)} ({pins.get(role, role)})"

    def add(sev, role, msg):
        out.append(Finding(sev, ref, name, rule[0], f"{where(role)} {msg}" if role else msg))

    kind = rule[0]
    if kind == "pico":
        return _pico(m, p, fam, out, stats)
    stats["checked"] += 1
    if kind == "conn":
        _, role, sev, why = rule
        pn = pin(role)
        n = m.net(ref, pn)
        if n is None or (len(m.nets.get(n, [])) < 2 and n not in m.flags):
            add(sev, role, "is not connected" + (f": {why}" if why else ""))
        return
    gnd_net = m.net(ref, pin("gnd") or pin("vss") or pin("vee") or "") if (pin("gnd") or pin("vss") or pin("vee")) else None
    gnds = set(GROUND) | ({gnd_net} if gnd_net else set())
    if kind == "cap":
        _, role, minf, sev, why = rule
        n = m.net(ref, pin(role))
        if n is None:
            return
        tot = sum(_farads(q) for g in gnds for q in m.two_pin_between(n, g, CAPS))
        if tot < minf * 0.999:
            add(sev, role, f"has {tot * 1e6:.3g} uF to GND on its net, below the {minf * 1e6:.3g} uF recommended: {why}")
        return
    if kind == "bias":      # the pin's net is ground, or has a resistor to ground (DC bias return for a floating sensor)
        _, role, sev, why = rule
        n = m.net(ref, pin(role))
        if n is not None and n not in gnds and not any(m.two_pin_between(n, g, {"Device:R"}) for g in gnds):
            add(sev, role, f"has no DC return to ground: {why}")
        return
    if kind == "same":       # two pins of this part must sit on the same net (e.g. AD8495 SENSE and OUT)
        _, a, b, sev, why = rule
        na, nb = m.net(ref, pin(a)), m.net(ref, pin(b))
        if na is None or nb is None or na != nb:
            add(sev, a, f"is not on the same net as {where(b)}: {why}")
        return
    if kind == "resab":
        _, a, b, sev, why = rule
        na, nb = m.net(ref, pin(a)), m.net(ref, pin(b))
        if na is None or nb is None or not m.two_pin_between(na, nb, {"Device:R"}):
            add(sev, a, f"has no resistor to {where(b)}: {why}")
        return
    if kind == "resgnd":
        _, role, sev, why = rule
        n = m.net(ref, pin(role))
        if n is None or not any(m.two_pin_between(n, g, {"Device:R"}) for g in gnds):
            add(sev, role, f"has no resistor to GND: {why}")
        return
    if kind == "pullup":
        _, role, sev, why = rule
        n = m.net(ref, pin(role))
        if n is None:
            return
        sup = m.supply_nets()
        has = any((other := m.net(q["ref"], "2" if num == "1" else "1")) in sup for q, num in m.on_net(n, {"Device:R"}))
        if not has:
            add(sev, role, f"has no pull-up resistor to a supply net: {why}")
        return
    if kind == "ind":
        _, role, sev, why = rule
        n = m.net(ref, pin(role))
        if n is not None and not m.on_net(n, {"Device:L", "Device:L_Iron"}):
            add(sev, role, f"has no inductor: {why}")
        return
    if kind == "dio":
        _, a, b, dk, sev, why = rule
        if dk == "boost":       # SW -> output rectifier: a diode with its anode (pin 2) on the SW net and its cathode elsewhere
            ns = m.net(ref, pin("sw"))
            ok = ns is not None and any(m.net(q["ref"], "2") == ns and m.net(q["ref"], "1") not in (None, ns) for q, _n in m.on_net(ns, DIODE_LIBS))
            add(sev, "sw", why) if not ok else None
            return
        na = (gnd_net if gnd_net in m.nets else next((g for g in GROUND if g in m.nets), None)) if a == "gnd" else m.net(ref, pin(a))
        nb = m.net(ref, pin(b))
        if na is None or nb is None:
            add(sev, b if na else a, why)
            return
        if dk == "catch":       # anode on GND, cathode on SW
            ok = any(m.net(q["ref"], "2") == na and m.net(q["ref"], "1") == nb for q, _n in m.on_net(na, DIODE_LIBS))
        else:                   # flyback: a diode across the two nets, any orientation (orientation vs the driver is not checked)
            ok = any({m.net(q["ref"], "1"), m.net(q["ref"], "2")} == {na, nb} for q, _n in m.on_net(na, DIODE_LIBS))
        if not ok:
            add(sev, a, why)
        return
    if kind == "xtal":
        _, sev, why = rule
        for role in ("a", "b"):
            n = m.net(ref, pin(role))
            if n is not None and not any(m.two_pin_between(n, g, CAPS) for g in GROUND):
                add(sev, role, f"has no capacitor to GND: {why}")
        return
    if kind == "v":
        _, role, lo, hi, vk, refrole, why = rule
        n = m.net(ref, pin(role))
        g = gnd_net if (refrole == "gnd" and gnd_net) else "GND"
        vp, vg = m.v(n), (m.v(g) if g in m.rails else 0.0)
        if vp is None:
            stats["skipped"] += 1
            stats["checked"] -= 1
            return
        vv = vp - (vg or 0.0)
        if vk == "abs" and vv > hi:
            add("error", role, f"sees {vv:g} V, above the {hi:g} V absolute maximum ({why})")
        if vk == "rec" and not (lo <= vv <= hi):
            add("warn", role, f"sees {vv:g} V, outside the recommended {lo:g}-{hi:g} V ({why})")
        return
    if kind == "vd":
        _, a, b, hi, vk, why = rule
        va, vb = m.v(m.net(ref, pin(a))), m.v(m.net(ref, pin(b)))
        if va is None or vb is None:
            stats["skipped"] += 1
            stats["checked"] -= 1
            return
        if va - vb > hi:
            add("error", a, f"is {va - vb:g} V above {where(b)}, over the {hi:g} V absolute maximum ({why})")


def _pico(m, p, fam, out, stats):
    ref, b = p["ref"], fam["board"]
    stats["checked"] += 3
    pw = [str(k) for k, v in b["power"].items() if v in ("VSYS", "VBUS", "3V3")]
    if not any(m.net(ref, k) and len(m.nets.get(m.net(ref, k), [])) >= 2 for k in pw):
        out.append(Finding("error", ref, fam["name"], "pico", "none of VSYS (39), VBUS (40), 3V3 (36) is connected: the board is unpowered"))
    if not any(m.net(ref, k) in GROUND for k, v in b["power"].items() if v in ("GND", "AGND")):
        out.append(Finding("error", ref, fam["name"], "pico", "no GND pin (3, 8, 13, 18, 23, 28, 33, 38) is on a ground net"))
    v36 = m.v(m.net(ref, "36"))
    if v36 is not None and m.net(ref, "36") and any(q["lib"] == "Simulation_SPICE:VDC" for q, _n in m.on_net(m.net(ref, "36"))):
        out.append(Finding("warn", ref, fam["name"], "pico", "pin 36 (3V3 OUT) is driven by a voltage source: 3V3 is the board's own regulator output, power it from VSYS/VBUS instead"))
    for pinno in b["gpio"]:
        v = m.v(m.net(ref, pinno))
        if v is None:
            stats["skipped"] += 1
        elif v > b["vmax_in"]:
            out.append(Finding("error", ref, fam["name"], "pico", f"GPIO pin {pinno} sees {v:g} V, above the {b['vmax_in']:g} V maximum for a 3.3 V GPIO (not 5 V tolerant)"))


def _generic(m: _Model, out: list[Finding], stats: dict) -> None:
    for p in m.parts.values():
        lib, val = p["lib"], str(p.get("value", "")).strip()
        if lib in ("Device:LED",):
            stats["checked"] += 1
            na, nk = m.net(p["ref"], "2"), m.net(p["ref"], "1")
            va, vk = m.v(na), m.v(nk)
            vf = cat.LEDS.get(val.lower(), cat.LEDS["red"])[0]
            if va is not None and (vk is not None or nk in GROUND) and va - (vk or 0.0) > vf + 0.5 and not (m.on_net(na, {"Device:R"}) or m.on_net(nk, {"Device:R"})):
                out.append(Finding("error", p["ref"], "LED", "led", f"anode and cathode sit directly on rails {va - (vk or 0.0):g} V apart with no series resistor (Vf about {vf:g} V): current is unlimited"))
            elif na and nk and not any(m.on_net(n, {"Device:R"}) or any(q["lib"] not in ("Device:C", "Device:C_Polarized") and q["ref"] != p["ref"] and q["lib"] != "Device:LED" for q, _n in m.on_net(n)) for n in (na, nk)):
                out.append(Finding("warn", p["ref"], "LED", "led", "no series resistor or driver found on either LED net"))
        elif lib in ("Device:D", "Device:D_Schottky") and val in cat.DIODES:
            stats["checked"] += 1
            vr = cat.DIODES[val][1]["vr"]
            vk, va = m.v(m.net(p["ref"], "1")), m.v(m.net(p["ref"], "2"))
            if vk is None or va is None:
                stats["skipped"] += 1
                stats["checked"] -= 1
            elif vk - va > vr:
                out.append(Finding("error", p["ref"], val, "diode", f"reverse voltage {vk - va:g} V exceeds the {vr:g} V rating (cat)"))
        elif lib in CAPS:
            stats["checked"] += 1
            vp, vn = m.v(m.net(p["ref"], "1")), m.v(m.net(p["ref"], "2"))
            vr = cat.cap_vr(p)
            if vp is None or vn is None:
                stats["skipped"] += 1
                stats["checked"] -= 1
                continue
            if lib == "Device:C_Polarized" and vn - vp > 0.3:
                out.append(Finding("error", p["ref"], "polarized cap", "cap", f"reverse-biased by {vn - vp:g} V (pin 1 is +): electrolytics fail when reversed"))
            if abs(vp - vn) > vr:
                out.append(Finding("error", p["ref"], "capacitor", "cap", f"sees {abs(vp - vn):g} V, above its {vr:g} V rating"))


def check(parts: list[dict], nets: dict[str, list[str]], fixture: dict | None = None, power_flags=(), no_connect=(), only=None) -> dict:
    """-> {"findings": [Finding], "errors": n, "warnings": n, "checked": n, "skipped": n, "uncovered": [refs], "covered": [refs]}."""
    m = _Model(parts, nets, fixture, power_flags, no_connect)
    out: list[Finding] = []
    stats = {"checked": 0, "skipped": 0}
    unc, cov = [], []
    for p in parts:
        if only is not None and p["ref"] not in only:      # harness-owned fixture parts are modelled, not the agent's to fix
            continue
        fam = _family(p)
        if fam is None:
            if p["lib"] in cat.PARTS and (cat.PARTS[p["lib"]].get("ic") or cat.PARTS[p["lib"]]["kind"] in ("reg", "buck", "boost", "gate", "adc", "dac", "hbridge", "ne555", "opamp")):
                unc.append(f"{p['ref']} ({p['lib']} {p.get('value', '')})".strip())
            continue
        cov.append(p["ref"])
        for rule in fam["rules"]:
            _eval(m, p, fam, rule, out, stats)
    _generic(m, out, stats)
    return {"findings": out, "errors": sum(f.sev == "error" for f in out), "warnings": sum(f.sev == "warn" for f in out),
            "checked": stats["checked"], "skipped": stats["skipped"], "uncovered": unc, "covered": cov}


def pin_metrics(parts, nets, fixture=None, power_flags=(), no_connect=(), only=None) -> dict[str, tuple[float, str]]:
    """{metric: (value, detail)} for the harness: pin_errors (gate), pin_warnings (advice), pin_rules_checked, pin_rules_skipped (voltage unknown)."""
    r = check(parts, nets, fixture, power_flags, no_connect, only)
    errs = "; ".join(f.text() for f in r["findings"] if f.sev == "error")
    warns = "; ".join(f.text() for f in r["findings"] if f.sev == "warn")
    note = f"{r['checked']} rules checked on {len(r['covered'])} part(s), {r['skipped']} voltage rules skipped (rail voltage unknown)" + (f"; no table for {r['uncovered']}" if r["uncovered"] else "")
    return {"pin_errors": (float(r["errors"]), (errs or "no datasheet-table errors") + f" [{note}]"),
            "pin_warnings": (float(r["warnings"]), (warns or "no datasheet-table warnings") + f" [{note}]"),
            "pin_rules_checked": (float(r["checked"]), note), "pin_rules_skipped": (float(r["skipped"]), note)}
