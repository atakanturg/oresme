"""Circuit DSL -> KiCad schematic (real library symbols, net label on every pin) + SPICE netlist + a connectivity
cross-check, so the circuit KiCad checks (ERC) is provably the circuit that is simulated."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import parts as catalogue
from .kicad import KICAD_CLI, KicadError
from .sexpr import find_symbol_text, symbol_pins

SUPPORTED = {"Device:R", "Device:C", "Device:L", "Device:LED", "Device:D", "Simulation_SPICE:VDC",
             "Simulation_SPICE:VSIN", "Simulation_SPICE:IDC", "Simulation_SPICE:OPAMP",
             "Transistor_BJT:Q_NPN_EBC", "Transistor_BJT:Q_PNP_EBC"} | catalogue.EXTRA_LIBS
GROUND = {"GND", "0"}


class CircuitError(ValueError):
    pass


@dataclass
class Circuit:
    parts: list[dict]                       # {"ref","lib","value"}
    nets: dict[str, list[str]]              # net -> ["R1.1", ...]  (pin NUMBER)
    power_flags: list[str] = field(default_factory=list)   # nets driven from outside (PWR_FLAG)
    no_connect: list[str] = field(default_factory=list)    # intentionally unconnected "U1.5"

    @staticmethod
    def from_json(text: str) -> "Circuit":
        d = json.loads(text) if isinstance(text, str) else text
        c = Circuit(d["parts"], d["nets"], d.get("power_flags", []), d.get("no_connect", []))
        c.validate()
        return c

    def validate(self) -> None:
        refs = [p["ref"] for p in self.parts]
        if len(set(refs)) != len(refs):
            raise CircuitError("duplicate part references")
        pin_of = {}
        for p in self.parts:
            if p["lib"] not in SUPPORTED:
                raise CircuitError(f"{p['ref']}: unsupported part {p['lib']}; supported: {sorted(SUPPORTED)}")
            lib, name = p["lib"].split(":")
            try:
                catalogue.validate_part(p)
            except ValueError as e:
                raise CircuitError(str(e)) from e
            p["_pins"] = {x[0]: x for x in symbol_pins(lib, name)}
        seen = {}
        for net, pins in self.nets.items():
            for pr in pins:
                ref, _, num = pr.partition(".")
                part = next((p for p in self.parts if p["ref"] == ref), None)
                if part is None or num not in part["_pins"]:
                    raise CircuitError(f"net {net}: unknown pin {pr}")
                if pr in seen:
                    raise CircuitError(f"pin {pr} is on two nets: {seen[pr]} and {net}")
                seen[pr] = net
        # circ1: pins stacked on ONE point of the KiCad symbol (DRV8871 GND/PGND/PAD, ...) are electrically one pin in KiCad. Joining them in the DSL keeps ERC/SPICE/KiCad in agreement.
        self.tied_stacked: list[str] = []
        for p in self.parts:
            at: dict[tuple, list[str]] = {}
            for num, pin in p["_pins"].items():
                at.setdefault((round(pin[3], 2), round(pin[4], 2)), []).append(num)
            for group in at.values():
                if len(group) < 2:
                    continue
                nets_ = {seen[f"{p['ref']}.{n}"] for n in group if f"{p['ref']}.{n}" in seen}
                if len(nets_) > 1:
                    raise CircuitError(f"{p['ref']}: pins {sorted(group)} are stacked on one point of the KiCad symbol (one electrical pin) but sit on different nets {sorted(nets_)}; put them on the same net")
                if len(nets_) == 1:
                    net = next(iter(nets_))
                    for n in group:
                        k = f"{p['ref']}.{n}"
                        if k not in seen:
                            seen[k] = net
                            self.nets[net] = list(self.nets[net]) + [k]
                            self.tied_stacked.append(k)
        self.pin_net = seen


def pin_node(c: Circuit, ref: str, num) -> str:
    """The SPICE node name `spice_netlist` gives pin `ref.num` (0 = ground, NC_<ref>_<pin> when unconnected)."""
    net = c.pin_net.get(f"{ref}.{num}")
    return ("0" if net in GROUND else re.sub(r"[^A-Za-z0-9_]", "_", net)) if net else f"NC_{ref}_{num}"


def _id() -> str:
    return str(uuid.uuid4())


def schematic_text(c: Circuit, title: str = "oresme") -> str:
    root = _id()
    libs, body = {}, []
    for lib, name in sorted({tuple(p["lib"].split(":")) for p in c.parts} | {("power", "PWR_FLAG")} if c.power_flags else
                            {tuple(p["lib"].split(":")) for p in c.parts}):
        txt = find_symbol_text(lib, name)
        libs[(lib, name)] = txt.replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)
    G = 50.8
    def place(i): return 25.4 + G * (i % 6), 38.1 + G * (i // 6)
    def eff(sz=1.27, extra=""): return f"(effects (font (size {sz} {sz})){extra})"
    idx = 0
    def instance(lib, name, ref, value, x, y):
        pins = "".join(f'(pin "{n}" (uuid "{_id()}"))' for n in sorted({p[0] for p in symbol_pins(lib, name)}))
        return (f'(symbol (lib_id "{lib}:{name}") (at {x} {y} 0) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) '
                f'(dnp no) (uuid "{_id()}") (property "Reference" "{ref}" (at {x + 3.81} {y - 2.54} 0) {eff()}) '
                f'(property "Value" "{value}" (at {x + 3.81} {y + 2.54} 0) {eff()}) '
                f'(property "Footprint" "" (at {x} {y} 0) {eff(extra=" (hide yes)")}) (property "Datasheet" "" (at {x} {y} 0) {eff(extra=" (hide yes)")}) '
                f'{pins} (instances (project "{title}" (path "/{root}" (reference "{ref}") (unit 1)))))')
    def label(net, x, y, ang): return f'(label "{net}" (at {x} {y} {ang}) {eff(extra=" (justify left bottom)")} (uuid "{_id()}"))'
    for p in c.parts:
        lib, name = p["lib"].split(":")
        x, y = place(idx); idx += 1
        body.append(instance(lib, name, p["ref"], p.get("value", ""), x, y))
        for num, pin in p["_pins"].items():
            px, py, ang = round(x + pin[3], 4), round(y - pin[4], 4), (int(pin[5]) + 180) % 360
            key = f'{p["ref"]}.{num}'
            if key in c.pin_net:
                body.append(label(c.pin_net[key], px, py, ang))
            elif key in c.no_connect:
                body.append(f'(no_connect (at {px} {py}) (uuid "{_id()}"))')
    for k, net in enumerate(c.power_flags):
        x, y = place(idx); idx += 1
        body.append(instance("power", "PWR_FLAG", f"#FLG0{k + 1}", "PWR_FLAG", x, y))
        pin = symbol_pins("power", "PWR_FLAG")[0]
        body.append(label(net, round(x + pin[3], 4), round(y - pin[4], 4), 0))
    libtxt = "\n".join(libs.values())
    return (f'(kicad_sch (version 20250114) (generator "oresme") (generator_version "9.0") (uuid "{root}") (paper "A3")\n'
            f'(lib_symbols\n{libtxt}\n)\n' + "\n".join(body) + '\n(sheet_instances (path "/" (page "1")))\n)\n')


# ---------------- SPICE ----------------
MODELS = {
    "DLED": ".model DLED D(IS=1e-18 N=1.9 RS=3)   * generic red LED, Vf ~1.9 V at 10 mA (assumption)",
    "DGEN": ".model DGEN D(IS=2.5n N=1.75 RS=0.6 CJO=4p) * generic small-signal diode (assumption)",
}
OPAMP_SUBCKT = """.subckt OPAMP_GEN inp inn vcc vee out
E1 e 0 inp inn 1e5
R1 e o1 1k
C1 o1 0 15.9u
B1t t 0 V=0.5*(v(o1)+v(vee)+sqrt((v(o1)-v(vee))*(v(o1)-v(vee))+1e-4))
B1 out 0 V=0.5*(v(t)+v(vcc)-sqrt((v(t)-v(vcc))*(v(t)-v(vcc))+1e-4))
.ends OPAMP_GEN   * generic op-amp: A0=1e5, GBW=1 MHz, output smoothly clamped to the rails (10 mV corner; a hard clamp stops DC convergence in feedback circuits), ideal inputs (assumption)"""


def _src(prefix, ref, a, b, value):
    v = value.strip()
    if re.fullmatch(r"[-+0-9.eEkKmMuUnNpPgGfFtT]+", v):
        v = f"DC {v}"
    return f"{prefix}{ref} {a} {b} {v}"


def spice_netlist(c: Circuit, analysis: list[str], title: str = "oresme circuit", bf_scale: dict | None = None, sense: bool = False) -> str:
    node = lambda net: "0" if net in GROUND else re.sub(r"[^A-Za-z0-9_]", "_", net)
    pn = lambda ref, n: node(c.pin_net[f"{ref}.{n}"]) if f"{ref}.{n}" in c.pin_net else f"NC_{ref}_{n}"
    lines, models, qmodels, extra = [title], set(), [], {}
    for p in c.parts:
        r, v, lib = p["ref"], p.get("value", ""), p["lib"]
        ex = catalogue.spice_lines(p, pn, extra, sense)
        if ex is not None:
            lines += ex
            continue
        if lib == "Device:R": lines.append(f"R_{r} {pn(r,1)} {pn(r,2)} {v} tc1=1e-4")
        elif lib == "Device:C": lines.append(f"C_{r} {pn(r,1)} {pn(r,2)} {v}")
        elif lib == "Device:L": lines.append(f"L_{r} {pn(r,1)} {pn(r,2)} {v}")
        elif lib == "Device:LED": lines.append(f"D_{r} {pn(r,2)} {pn(r,1)} DLED"); models.add("DLED")
        elif lib == "Device:D": lines.append(f"D_{r} {pn(r,2)} {pn(r,1)} DGEN"); models.add("DGEN")
        elif lib == "Simulation_SPICE:VDC" or lib == "Simulation_SPICE:VSIN": lines.append(_src("V_", r, pn(r, 1), pn(r, 2), v))
        elif lib == "Simulation_SPICE:IDC": lines.append(_src("I_", r, pn(r, 1), pn(r, 2), v))
        elif lib in ("Transistor_BJT:Q_NPN_EBC", "Transistor_BJT:Q_PNP_EBC"):
            kind = "NPN" if "NPN" in lib else "PNP"
            bf = float(p.get("bf", 200)) * (bf_scale or {}).get(r, 1.0)
            lines.append(f"Q_{r} {pn(r,3)} {pn(r,2)} {pn(r,1)} QM_{r}")
            models.add(f"Q:{r}")
            qmodels.append(f".model QM_{r} {kind}(IS=1e-14 BF={bf:g} VAF=100 CJE=8p CJC=4p TF=0.4n)   * generic small-signal BJT, BF={bf:g} (assumption)")
        elif lib == "Simulation_SPICE:OPAMP":
            lines.append(f"X_{r} {pn(r,1)} {pn(r,2)} {pn(r,3)} {pn(r,4)} {pn(r,5)} OPAMP_GEN"); models.add("OPAMP")
    out = lines + [MODELS[m] for m in sorted(models) if m in MODELS] + qmodels + list(extra.values()) + ([OPAMP_SUBCKT] if "OPAMP" in models else []) + analysis
    return "\n".join(out) + "\n.end\n"


# ---------------- KiCad ERC + consistency ----------------
def kicad_netlist_root(sch: Path):
    """KiCad's own netlist (kicadxml) of a schematic, as an ElementTree root."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "n.xml"
        proc = subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(sch)],
                              capture_output=True, text=True, timeout=120)
        if not out.exists():
            raise KicadError((proc.stdout + proc.stderr)[-500:])
        return ET.parse(out).getroot()


def kicad_connectivity(sch: Path) -> dict[str, set[str]]:
    root = kicad_netlist_root(sch)
    nets = {}
    for n in root.iter("net"):
        name = n.get("name", "").lstrip("/")
        nodes = {f'{x.get("ref")}.{x.get("pin")}' for x in n.iter("node") if not x.get("ref", "").startswith("#")}
        if nodes:
            nets[name] = nodes
    return nets


def connectivity_matches(c: Circuit, sch: Path) -> tuple[bool, str]:
    """Same pin groupings in KiCad's own netlist as in the DSL (net names may differ for unnamed/power nets)."""
    kicad = {frozenset(v) for v in kicad_connectivity(sch).values() if len(v) > 0}
    mine = {frozenset(v) for v in c.nets.values() if v}
    mine_multi = {g for g in mine if len(g) > 0}
    missing = [sorted(g) for g in mine_multi if g not in kicad]
    return (not missing, f"net groups missing/different in KiCad: {missing}" if missing else "ok")
