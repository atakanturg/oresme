"""Synthetic layout test boards (no simulation): a ~30-part three-stage op-amp chain with supply decoupling, LED and clamp diodes."""


def board30(stages=3):
    P = lambda ref, lib, value="": {"ref": ref, "lib": lib, "value": value}
    parts = [P("J1", "Simulation_SPICE:VSIN", "SIN(0 1 1k)"), P("J2", "Simulation_SPICE:VDC", "5"), P("J3", "Simulation_SPICE:VDC", "0")]
    nets = {"VCC": ["J2.1"], "GND": ["J2.2", "J3.2", "J1.2"], "IN": ["J1.1"], "OUT": ["J3.1"]}
    prev = "IN"
    for k in range(1, stages + 1):
        u, ra, rb, rc, cc, cf, d = f"U{k}", f"R{k}A", f"R{k}B", f"R{k}C", f"C{k}D", f"C{k}F", f"D{k}"
        parts += [P(u, "Simulation_SPICE:OPAMP", "LM358"), P(ra, "Device:R", "10k"), P(rb, "Device:R", "10k"), P(rc, "Device:R", "1k"),
                  P(cc, "Device:C", "100n"), P(cf, "Device:C", "10p"), P(d, "Device:D", "1N4148")]
        inn, out = f"N{k}M", f"N{k}O" if k < stages else "OUT"
        nets.setdefault(prev, []).append(f"{ra}.1")
        nets[f"N{k}P"] = [f"{ra}.2", f"{u}.1", f"{rc}.1"]
        nets.setdefault("GND", []).append(f"{rc}.2")
        nets[inn] = [f"{u}.2", f"{rb}.1", f"{cf}.1"]
        nets.setdefault(out, []).extend([f"{u}.5", f"{rb}.2", f"{cf}.2", f"{d}.2"])
        nets.setdefault("GND", []).append(f"{d}.1")
        nets["VCC"] += [f"{u}.3", f"{cc}.1"]
        nets["GND"] += [f"{cc}.2"]
        nets.setdefault("VEE_" + u, []).append(f"{u}.4")
        nets["GND"].append(f"{u}.4")
        del nets["VEE_" + u]
        prev = out
    parts += [P("R9", "Device:R", "330"), P("D9", "Device:LED", "LED"), P("C9", "Device:C", "10u"), P("C8", "Device:C", "100n"),
              P("R8", "Device:R", "100k"), P("R7", "Device:R", "2k")]
    nets["VCC"] += ["R9.1", "C9.1", "C8.1", "R7.1"]
    nets["LEDK"] = ["R9.2", "D9.2"]
    nets["GND"] += ["D9.1", "C9.2", "C8.2", "R8.2"]
    nets["OUT"] += ["R8.1"]
    nets["TAP"] = ["R7.2"]
    return {"parts": parts, "nets": nets, "power_flags": ["VCC", "GND"]}
