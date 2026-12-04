"""Object-class checklists for free-form circuit requests ("class-D amp", "USB-C PD sink", "thermocouple front-end", ...).

A class lives in harness/defaults.json objects[<class>] with `aliases`/`patterns` (matched against the objective) and `checklist`: a list of
item ids defined here. Each item is a STRUCTURAL predicate over the agent's netlist (parts + nets) answering "is the thing a bench engineer would
refuse to build without, present?". Presence is not correctness: a TVS that exists may still be the wrong voltage. Items say what they check.
Result metric: chk_missing (count over all matched classes); detail lists class:item for each miss. Gate E-CHK-1 (free-form electronics only).
EVIDENCE: library-typical practice, UNVERIFIED against a standard; heuristics are deliberately conservative about what counts as present."""
from __future__ import annotations

import re

from . import parts as cat
from .eseries import parse_value

GND = {"GND", "0"}
SRC_LIBS = {"Simulation_SPICE:VDC", "Simulation_SPICE:VSIN", "Simulation_SPICE:IDC"}


class Ctx:
    def __init__(self, circuit: dict):
        self.parts = {p["ref"]: p for p in circuit["parts"]}
        self.nets = circuit["nets"]
        self.pin_net: dict[str, str] = {}
        for n, pins in self.nets.items():
            for pr in pins:
                self.pin_net[pr] = n

    def kind(self, p) -> str:
        return (cat.PARTS.get(p["lib"]) or {}).get("kind", "") or ("res" if p["lib"] == "Device:R" else "cap" if p["lib"] == "Device:C" else "ind" if p["lib"] == "Device:L" else
                                                                  "led" if p["lib"] == "Device:LED" else "bjt" if p["lib"].startswith("Transistor_BJT") else "diode" if p["lib"] == "Device:D" else "source" if p["lib"] in SRC_LIBS else "opamp" if "OPAMP" in p["lib"] else "")

    def of(self, *kinds):
        return [p for p in self.parts.values() if self.kind(p) in kinds]

    def val(self, p) -> float:
        try:
            return parse_value(str(p.get("value", "")).split()[0])
        except Exception:
            return float("nan")

    def pins(self, p) -> dict[str, str]:      # pin number -> net
        return {k.partition(".")[2]: n for k, n in self.pin_net.items() if k.partition(".")[0] == p["ref"]}

    def nets_of(self, p) -> list[str]:
        return list(self.pins(p).values())

    def two(self, p) -> tuple[str, str]:
        ns = self.nets_of(p)
        return (ns + ["", ""])[:2] if len(ns) >= 2 else ("", "")

    def on_net(self, net: str, *kinds):
        return [p for p in self.of(*kinds) if net in self.nets_of(p)]

    def ext_nets(self) -> set[str]:          # nets that leave the board through a connector or a source (barrel/USB/J pins), excluding GND
        s = set()
        for p in self.parts.values():
            if self.kind(p) in ("conn", "source") or p["lib"].startswith("Connector"):
                s |= {n for n in self.nets_of(p) if n not in GND}
        return s

    def supply_nets(self) -> set[str]:
        s = set()
        for p in self.parts.values():
            if p["lib"] == "Simulation_SPICE:VDC":
                s |= {n for n in self.nets_of(p) if n not in GND}
        return s

    def cap_to_gnd(self, net: str, lo=0.0, hi=1e9):
        out = []
        for p in self.of("cap", "cap_pol"):
            a, b = self.two(p)
            if ((a == net and b in GND) or (b == net and a in GND)) and lo <= self.val(p) <= hi:
                out.append(p)
        return out

    def res_between_nets(self, net: str):
        """resistors with one end on `net`: [(part, other_net)]"""
        out = []
        for p in self.of("res"):
            a, b = self.two(p)
            if a == net:
                out.append((p, b))
            elif b == net:
                out.append((p, a))
        return out


# ------------------------------------------------------------------ items: id -> (text, predicate(Ctx)->bool)
def _bulk_cap(c: Ctx):
    nets = {n for n in c.nets if n not in GND}
    return any(c.cap_to_gnd(n, 4.7e-6) for n in nets)


def _input_protection(c: Ctx):
    if c.of("fuse") or c.of("tvs"):
        return True
    ext = c.ext_nets()
    for p in c.of("zener"):
        if any(n in ext for n in c.nets_of(p)) and any(n in GND for n in c.nets_of(p)):
            return True
    return _series_element(c)


def _series_element(c: Ctx):
    ext = c.ext_nets()
    for p in c.of("diode") + c.of("pmos"):
        ns = set(c.nets_of(p))
        if ns & ext and len(ns - GND) >= 2:
            return True
    return False


def _tvs_on_connector(c: Ctx):
    """every non-power connector net has a clamp (TVS/zener/diode) to a rail or ground, or a series resistor"""
    conn_nets = set()
    for p in c.parts.values():
        if p["lib"].startswith("Connector") and not p["lib"].endswith(("Barrel_Jack",)):
            conn_nets |= {n for n in c.nets_of(p) if n not in GND}
    if not conn_nets:
        return False
    clamps = c.of("tvs", "zener", "diode")
    hit = set()
    for p in clamps:
        hit |= set(c.nets_of(p))
    return bool(hit & conn_nets) and all(n in hit or c.res_between_nets(n) for n in conn_nets)


def _i2c_pullups(c: Ctx):
    sda_scl = [n for n in c.nets if re.search(r"(^|_)(SDA|SCL)", n.upper())]
    if not sda_scl:
        return None
    sup = c.supply_nets() | {n for n in c.nets if re.search(r"3V3|VDD|VCC|5V|\+3|\+5", n.upper())}
    return all(any(o in sup for _, o in c.res_between_nets(n)) for n in sda_scl)


def _lc_filter(c: Ctx):
    for L in c.of("ind", "ind_pwr"):
        a, b = c.two(L)
        for net in (a, b):
            if net not in GND and c.cap_to_gnd(net, 1e-9):
                return True
        # differential (BTL) filters: capacitor across the two inductor outputs / across the load
    caps = c.of("cap")
    for L in c.of("ind", "ind_pwr"):
        for net in c.two(L):
            if any(net in c.two(p) for p in caps if c.val(p) >= 1e-9):
                return True
    return False


def _gate_r(c: Ctx):
    fets = c.of("nmos", "pmos")
    if not fets:
        return None
    for f in fets:
        g = c.pins(f).get(cat.PARTS[f["lib"]]["roles"]["g"])
        if not g or not c.res_between_nets(g):
            return False
    return True


def _gate_pulldown(c: Ctx):
    fets = c.of("nmos", "pmos")
    if not fets:
        return None
    for f in fets:
        roles = cat.PARTS[f["lib"]]["roles"]
        pins = c.pins(f)
        g, s = pins.get(roles["g"]), pins.get(roles["s"])
        ok = any(o in (GND | {s}) for _, o in c.res_between_nets(g)) if g else False
        # a gate net driven only by a push-pull IC output without any resistor is not "defined at power-up"
        if not ok:
            return False
    return True


def _shunt(c: Ctx):
    sh = [p for p in c.of("res") if c.val(p) <= 1.0 and c.val(p) > 0]
    if not sh:
        return False
    for p in sh:
        ns = set(c.two(p))
        # a shunt that only ever sees an ideal test current source is not in the power path
        isrc = {q["ref"] for q in c.parts.values() if q["lib"] == "Simulation_SPICE:IDC" and set(c.nets_of(q)) & ns}
        others = [q for q in c.parts.values() if q["ref"] not in isrc and q["ref"] != p["ref"] and set(c.nets_of(q)) & ns - GND and q["lib"] not in SRC_LIBS]
        if len(others) >= 2:
            return True
    return False


def _sense_amp(c: Ctx):
    sh = [p for p in c.of("res") if 0 < c.val(p) <= 1.0]
    amps = c.of("opamp", "csa", "tcamp")
    nets = {n for p in sh for n in c.two(p) if n not in GND}
    for a in amps:
        for n in c.nets_of(a):
            if n in nets:
                return True
        # via a resistor hop
        for n in c.nets_of(a):
            if any(o in nets for _, o in c.res_between_nets(n)):
                return True
    return False


def _flag_out(c: Ctx):
    cmp_ = [p for p in c.of("opamp") if str(p.get("value", "")) in cat.COMPARATORS]
    if not cmp_:
        return False
    conn_nets = {n for p in c.parts.values() if p["lib"].startswith("Connector") for n in c.nets_of(p)}
    outs = set()
    for a in cmp_:
        outs.add(c.pins(a).get("5"))
    return bool(outs & conn_nets) or any(o in conn_nets for n in outs if n for _, o in c.res_between_nets(n))


def _supply_monitor(c: Ctx):
    """divider from a supply net feeding a comparator/op-amp/ADC/MCU input (UVLO / brown-out / battery-voltage monitor)"""
    sup = c.supply_nets() | c.ext_nets() | {n for p in c.of("cell", "charger", "reg", "buck", "boost") for n in c.nets_of(p) if n not in GND}
    amps = c.of("opamp", "adc", "mcu")
    conn_nets = {n for p in c.parts.values() if p["lib"].startswith("Connector") for n in c.nets_of(p)}      # an external MCU/ADC on a connector pin counts
    for s in sup:
        for r1, mid in c.res_between_nets(s):
            if mid in GND:
                continue
            if (any(mid in c.nets_of(a) for a in amps) or mid in conn_nets) and any(o in GND for _, o in c.res_between_nets(mid)):
                return True
    return False


def _led_limit(c: Ctx):
    leds = c.of("led")
    return bool(leds) and all(any(n for n in c.nets_of(l)) and (c.res_between_nets(c.two(l)[0]) or c.res_between_nets(c.two(l)[1]) or c.of("nmos", "pmos", "bjt")) for l in leds)


def _ntc(c: Ctx):
    return bool(c.of("ntc", "tcamp")) or any("LM35" in str(p.get("value", "")).upper() or "TMP" in str(p.get("value", "")).upper() for p in c.parts.values())


def _reverse_polarity(c: Ctx):
    return _series_element(c) or bool(c.of("fuse") and c.of("zener", "tvs"))


def _crowbar_or_limit(c: Ctx):
    return bool(c.of("fuse")) or bool(c.of("tvs", "zener"))


def _decoupled_power_stage(c: Ctx):
    sw = c.of("nmos", "pmos", "hbridge", "buck", "boost")
    if not sw:
        return None
    # a bulk electrolytic AND a ceramic on the same (non-ground) net as the switch supply pin
    nets = {n for p in sw for n in c.nets_of(p) if n not in GND}
    return any(c.cap_to_gnd(n, 4.7e-6) and c.cap_to_gnd(n, 10e-9, 3e-6) for n in nets)


def _kind_present(*k):
    return lambda c: bool(c.of(*k))


def _lowpass(c: Ctx):
    """an R (or L) in series followed by a shunt C to ground on some signal net: any RC low-pass hop"""
    for p in c.of("res"):
        for net in c.two(p):
            if net not in GND and c.cap_to_gnd(net, 1e-12):
                return True
    return False


def _output_clamp(c: Ctx):
    """fault clamp or series R protecting an ADC/MCU analogue input, or an op-amp whose supply rail is the ADC rail"""
    adcs = c.of("adc", "mcu")
    if not adcs:
        return None
    nets = {n for a in adcs for n in c.nets_of(a) if n not in GND}
    return any(set(c.nets_of(d)) & nets for d in c.of("diode", "zener", "tvs")) or any(c.res_between_nets(n) and c.cap_to_gnd(n) for n in nets)


def _watchdog(c: Ctx):
    """a timer/RC-retriggerable element: NE555 or a comparator + RC, or a MCU 'WDT' named net"""
    if c.of("ne555") or any("WDT" in n.upper() or "WATCHDOG" in n.upper() for n in c.nets):
        return True
    sup = c.supply_nets() | {n for n in c.nets if re.search(r"3V3|VCC|VDD|\+5|\+3|V3", n.upper())}
    for a in c.of("opamp"):        # a comparator input on an RC timing node: resistor from a supply AND a capacitor to ground
        for n in c.nets_of(a):
            if n in GND or n in sup:
                continue
            if any(o in sup for _, o in c.res_between_nets(n)) and c.cap_to_gnd(n, 1e-9):
                return True
    return False


def _estop_path(c: Ctx):
    """a switch (E-stop) in series with an enable/gate-drive path or a relay/contactor coil"""
    return bool(c.of("switch")) and (bool(c.of("relay", "nmos", "pmos", "gate")) or any("ESTOP" in n.upper() or "E_STOP" in n.upper() for n in c.nets))


def _cell_fuse(c: Ctx):
    return bool(c.of("fuse")) or bool(c.of("tvs"))


def _soft_start(c: Ctx):
    for f in c.of("pmos", "nmos"):
        g = c.pins(f).get(cat.PARTS[f["lib"]]["roles"]["g"])
        if g and c.res_between_nets(g) and c.cap_to_gnd(g, 1e-9) is not None and any(True for _ in [0] if c.cap_to_gnd(g, 1e-9)):
            return True
        if g:
            for q in c.of("cap"):
                if g in c.two(q) and c.val(q) >= 1e-9 and c.res_between_nets(g):
                    return True
    return bool(c.of("ntc", "charger"))


ITEMS: dict[str, tuple[str, callable]] = {
    "bulk_cap": ("bulk capacitor (>= 4.7 uF) from the supply/input rail to GND", _bulk_cap),
    "input_protection": ("input protection: fuse, TVS, or series diode/PMOS reverse-polarity element on the external supply", _input_protection),
    "reverse_polarity": ("reverse-polarity protection (series diode/PMOS in the supply path)", _reverse_polarity),
    "tvs_on_connectors": ("ESD/TVS clamp (or series resistor) on every external signal connector net", _tvs_on_connector),
    "i2c_pullups": ("pull-up resistors from SDA and SCL to the logic supply", _i2c_pullups),
    "lc_filter": ("second-order LC low-pass (series inductor, shunt capacitor) on the switched output", _lc_filter),
    "gate_series_r": ("series gate resistor on every power MOSFET", _gate_r),
    "gate_pulldown": ("gate pull-down/pull-up resistor so the FET is off while the driver is undefined", _gate_pulldown),
    "shunt_in_path": ("current-sense shunt (<= 1 ohm) that sits in the real load path (not only across an ideal test source)", _shunt),
    "sense_amp": ("amplifier/comparator input connected to the shunt (directly or via a resistor)", _sense_amp),
    "flag_output": ("a comparator output reaches a connector as a fault/stall flag", _flag_out),
    "supply_monitor": ("divider from the supply into a comparator/ADC/MCU input (UVLO / brown-out / battery monitor)", _supply_monitor),
    "led_limit": ("every LED has a current-limiting resistor or a current-controlled transistor", _led_limit),
    "temp_sensor": ("a temperature sensor (NTC thermistor or IC sensor) for cold-junction compensation", _ntc),
    "power_stage_decoupling": ("power-stage supply has BOTH a bulk capacitor (>= 4.7 uF) and a ceramic (10 nF - 3 uF)", _decoupled_power_stage),
    "rc_lowpass": ("an RC low-pass (series R + shunt C) on the signal path", _lowpass),
    "adc_input_clamp": ("ADC/MCU analogue input has a clamp or series R + C", _output_clamp),
    "watchdog": ("a watchdog/retriggerable timeout element (555 or WDT-named net)", _watchdog),
    "estop_path": ("an E-stop switch in series with an enable / gate-drive / relay path", _estop_path),
    "fuse_or_clamp": ("fuse or TVS/zener on the supply entry", _crowbar_or_limit),
    "has_mosfet_halfbridge": ("at least two power MOSFETs (a half bridge) or an H-bridge IC", lambda c: len(c.of("nmos", "pmos")) >= 2 or bool(c.of("hbridge"))),
    "has_regulator": ("a regulator/converter creates the logic rail (LDO, buck, boost)", _kind_present("reg", "buck", "boost")),
    "has_mcu": ("an MCU board part", _kind_present("mcu")),
    "has_555_or_comparator": ("a 555 or comparator oscillator/modulator", lambda c: bool(c.of("ne555")) or any(str(p.get("value", "")) in cat.COMPARATORS for p in c.of("opamp"))),
    "has_adc": ("an ADC part", _kind_present("adc")),
    "has_opamp": ("an op-amp / instrumentation / thermocouple amplifier stage", _kind_present("opamp", "tcamp", "csa")),
    "has_cell": ("a battery cell source part", _kind_present("cell")),
    "has_charger": ("a charger IC part (e.g. MCP73831) - not a bare resistor + source", _kind_present("charger", "bms")),
    "has_pd": ("a USB-PD sink controller part (e.g. CH224K) on the Type-C CC lines", _kind_present("pd")),
    "soft_start": ("inrush limiting: a FET with RC-slowed gate, an NTC/series resistor with a bypass, or a charger/hot-swap IC", lambda c: _soft_start(c)),
}

_MODEL_CLASSES = None


def class_items(objective: str) -> dict[str, list[str]]:
    """matched defaults.json classes (those that carry a checklist) -> item ids"""
    from oresme.harness.intent import load_defaults, matched_objects
    d = load_defaults()
    return {o: d["objects"][o]["checklist"] for o in matched_objects(objective, d) if d["objects"][o].get("checklist")}


def run(circuit: dict, objective: str) -> dict:
    """{'classes':[...], 'missing':[(class,item,text)], 'checked': n, 'skipped': n}. None from a predicate = not applicable (skipped)."""
    ci = class_items(objective)
    c = Ctx(circuit)
    miss, checked, skipped = [], 0, 0
    for cls, items in ci.items():
        for it in items:
            text, fn = ITEMS[it]
            try:
                r = fn(c)
            except Exception:
                r = False
            if r is None:
                skipped += 1
                continue
            checked += 1
            if not r:
                miss.append((cls, it, text))
    return {"classes": list(ci), "missing": miss, "checked": checked, "skipped": skipped}


def brief_text(objective: str) -> str:
    ci = class_items(objective)
    if not ci:
        return ""
    lines = ["Object-class checklist (the harness checks these structurally; a missing item blocks delivery as E-CHK-1):"]
    for cls, items in ci.items():
        lines.append(f"- {cls.replace('_', ' ')}: " + "; ".join(ITEMS[i][0] for i in items))
    from oresme.harness.intent import load_defaults
    od = load_defaults()["objects"]
    for cls in ci:
        for h in od[cls].get("hints", []):
            lines.append(f"  hint ({cls}): {h}")
    lines.append("Also call xcheck at least once (hand-calculation of a gain/corner/ripple/threshold vs the simulated metric): required for these classes (E-XCHK-1/2).")
    lines.append("Claims must be about what your DESIGN produces (outputs, thresholds, gains, ripple); constants, supply echoes and ideal test-source readbacks are rejected (E-CLAIM-1). "
                 "Claim both bounds of each stated number on at least two distinct metrics. Put the real load/sensor/motor model in the bench, not an ideal source standing in for the circuit.")
    return "\n".join(lines)
