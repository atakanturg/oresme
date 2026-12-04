"""Read hand edits made in KiCad back into Oresme's source of truth (design.json) using KiCad's own netlist."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from oresme.tools.circuit import SUPPORTED, Circuit, CircuitError, kicad_netlist_root
from oresme.tools.kicad import KicadError


class ReadbackError(Exception):
    """The edited schematic cannot be expressed in the circuit DSL; message is user-facing."""


def circuit_from_root(root, previous: dict | None = None) -> tuple[dict, list[str]]:
    """KiCad kicadxml netlist -> (design dict {circuit, analysis, probes}, notes)."""
    previous = previous or {}
    parts, unsupported, flag_parts = [], [], set()
    for c in root.iter("comp"):
        ref = c.get("ref", "")
        ls = c.find("libsource")
        lib = f'{ls.get("lib")}:{ls.get("part")}' if ls is not None else "?"
        if ref.startswith("#"):
            if lib == "power:PWR_FLAG":
                flag_parts.add(ref)
            continue
        val = c.findtext("value") or ""
        if lib not in SUPPORTED:
            unsupported.append(f"{ref} ({lib}{', ' + val if val else ''})")
        else:
            parts.append({"ref": ref, "lib": lib, "value": val})
    if unsupported:
        raise ReadbackError(
            "your schematic contains parts Oresme cannot model: " + ", ".join(unsupported)
            + ". Supported: " + ", ".join(sorted(SUPPORTED)))
    nets, no_connect, flags = {}, [], []
    for n in root.iter("net"):
        name = (n.get("name") or "").lstrip("/")
        pins = [f'{x.get("ref")}.{x.get("pin")}' for x in n.iter("node") if not x.get("ref", "").startswith("#")]
        if any(x.get("ref") in flag_parts for x in n.iter("node")) and name:
            flags.append(name)
        if not pins:
            continue
        if name.startswith("unconnected-") and len(pins) == 1:
            no_connect += pins
        else:
            nets[name or f"N_{pins[0].replace('.', '_')}"] = sorted(pins)
    old = (previous.get("circuit") or {}).get("power_flags", [])
    flags = sorted(set(flags) | {f for f in old if f in nets})
    circuit = {"parts": parts, "nets": nets, "power_flags": flags, "no_connect": sorted(no_connect)}
    try:
        Circuit.from_json(json.loads(json.dumps(circuit)))
    except (CircuitError, KeyError, ValueError) as e:
        raise ReadbackError(f"your edited schematic does not map onto Oresme's circuit model: {e}") from e
    notes = []
    if not parts:
        raise ReadbackError("the edited schematic has no components Oresme recognises")
    gone = [p for p in (previous.get("probes") or {}).get("ac", []) if p not in nets]
    if gone:
        notes.append(f"probe nets {gone} no longer exist in your schematic; the agent will pick new probes.")
    return {"circuit": circuit, "analysis": previous.get("analysis", []), "probes": previous.get("probes", {})}, notes


def design_from_schematic(sch: Path, previous: dict | None = None, load=None) -> tuple[dict, list[str]]:
    try:
        root = (load or kicad_netlist_root)(sch)
    except (KicadError, OSError, subprocess.TimeoutExpired) as e:
        raise ReadbackError(f"could not read your saved schematic with kicad-cli: {e}") from e
    except Exception as e:  # malformed XML etc.
        raise ReadbackError(f"could not parse KiCad's netlist of your schematic: {e}") from e
    return circuit_from_root(root, previous)
