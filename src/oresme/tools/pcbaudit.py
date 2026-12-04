"""Engineering-quality audit of a finished .kicad_pcb (independent of the builder, so it also judges hand/agent-edited boards).
Gates DRC cannot see: power trace width vs IPC-2221, footprint-vs-value plausibility, silkscreen refs, switching hot-loop size.
All figures CALCULATED from the board file; thresholds are rules of thumb (see each docstring)."""
from __future__ import annotations

import math
import re
from pathlib import Path

from oresme.harness.validation import Evidence, Measurement
from oresme.tools.pcb import ipc2221_width_mm

POWER_NET = re.compile(r"^/?(VIN|VOUT|VBUS|VBAT|VCC|VDD|VSS|VPP|SW\d*|PGND|GND|\+?\d+V\d*|[+-]\d+V\d*|V\+|VREG\w*|VIN\d|VOUT\d)$", re.I)
DEFAULT_A = 1.0        # amps assumed for a power-named net with no declared/simulated current
MIN_DECLARED_A = 0.5   # declared/simulated nets at or above this must meet IPC-2221
HOTLOOP_MAX_MM = 8.0
MLCC_MAX_UF = {"0201": 0.1, "0402": 10.0, "0603": 22.0, "0805": 47.0, "1206": 100.0, "1210": 100.0, "1812": 100.0}
IND_MAX_A = {"0402": 0.3, "0603": 0.6, "0805": 1.0, "1008": 1.5, "1206": 1.5, "1210": 2.5, "1812": 4.0}


def _parse(txt: str):
    toks = re.findall(r'"(?:[^"\\]|\\.)*"|\(|\)|[^\s()]+', txt)
    st: list = [[]]
    for t in toks:
        if t == "(":
            st.append([])
        elif t == ")":
            n = st.pop(); st[-1].append(n)
        else:
            st[-1].append(t[1:-1] if t.startswith('"') else t)
    return st[0][0]


def _sub(n, name):
    return [c for c in n if isinstance(c, list) and c and c[0] == name]


def _f(n, name):
    s = _sub(n, name)
    return s[0] if s else None


def parse_value(v: str) -> float | None:
    m = re.match(r"^\s*([\d.]+)\s*([pnuµmkKMG]?)", str(v))
    if not m:
        return None
    mult = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}[m.group(2)]
    try:
        return float(m.group(1)) * mult
    except ValueError:
        return None


def load(pcb: Path) -> dict:
    root = _parse(Path(pcb).read_text())
    parts, segs = {}, []
    for fp in _sub(root, "footprint"):
        at = _f(fp, "at"); x, y, r = float(at[1]), float(at[2]), (float(at[3]) if len(at) > 3 else 0.0)
        ref = val = ""; silk = False
        for p in _sub(fp, "property"):
            if p[1] == "Reference":
                ref = p[2]; lay = _f(p, "layer"); silk = silk or bool(lay and "SilkS" in lay[1])
            elif p[1] == "Value":
                val = p[2]
        for t in _sub(fp, "fp_text"):
            if t[1] == "reference":
                lay = _f(t, "layer"); silk = silk or bool(lay and "SilkS" in lay[1])
        c, s = math.cos(math.radians(-r)), math.sin(math.radians(-r))
        pads = []
        for pd in _sub(fp, "pad"):
            pa = _f(pd, "at"); px, py = float(pa[1]), float(pa[2]); nt = _f(pd, "net")
            pads.append((pd[1], x + px * c - py * s, y + px * s + py * c, nt[-1] if nt and len(nt) > 1 else None))
        parts[ref] = {"fp": fp[1], "value": val, "x": x, "y": y, "silk": silk, "pads": pads}
    for sg in _sub(root, "segment"):
        nt = _f(sg, "net")
        segs.append((nt[-1] if nt else "", float(_f(sg, "width")[1]), float(_f(sg, "start")[1]), float(_f(sg, "start")[2]), float(_f(sg, "end")[1]), float(_f(sg, "end")[2])))
    zones = {(_f(z, "net_name") or _f(z, "net") or [0, ""])[-1] for z in _sub(root, "zone")}
    return {"parts": parts, "segs": segs, "zones": zones}


def trace_margin(b: dict, net_currents: dict | None = None, rise_c=10.0, oz=1.0, default_a=DEFAULT_A):
    """min over power nets of (narrowest segment width / IPC-2221 required width); and per-net needs for fix hints."""
    nc = dict(net_currents or {})
    default_a = max(default_a, DEFAULT_A)      # the 1 A floor on power-named nets always applies (even with empty simulated currents)
    need, worst = {}, {}
    names = {s[0] for s in b["segs"]}
    for n in names:
        i = nc.get(n, 0.0)
        if i < MIN_DECLARED_A and POWER_NET.match(n or ""):
            i = max(i, default_a)
        if i >= MIN_DECLARED_A and n not in b["zones"]:
            need[n] = ipc2221_width_mm(i, rise_c, oz)
            worst[n] = min(s[1] for s in b["segs"] if s[0] == n)
    margin = min((worst[n] / need[n] for n in need), default=9.99)
    return round(margin, 3), {n: (worst[n], need[n]) for n in need if worst[n] + 1e-9 < need[n]}


def footprint_value_bad(b: dict, net_currents: dict | None = None) -> list[str]:
    bad = []
    nc = net_currents or {}
    for ref, p in b["parts"].items():
        fp, v = p["fp"].split(":")[-1], p["value"]
        val = parse_value(v)
        if val is None:
            continue
        if ref.startswith("C") and "Elec" not in fp and "CP_" not in fp and "Radial" not in fp:
            m = re.search(r"C_(\d{4})", fp)
            if m and m.group(1) in MLCC_MAX_UF and val * 1e6 > MLCC_MAX_UF[m.group(1)] + 1e-9:
                bad.append(f"{ref} {v} in {fp}: ceramic {m.group(1)} tops out near {MLCC_MAX_UF[m.group(1)]:g}uF; use a larger package, parallel caps, or an electrolytic")
        elif ref.startswith("C"):
            m = re.search(r"(\d+\.?\d*)x(\d+\.?\d*)", fp) or re.search(r"D(\d+\.?\d*)mm", fp)
            if m:
                d = float(m.group(1)); ln = float(m.group(2)) if m.lastindex == 2 else 1.5 * d
                vr = max(6.3, d)    # rated volts unknown; assume the lowest common rating for the can
                cap_uf = 12.0 * (math.pi / 4 * d * d * ln) / vr
                if val * 1e6 > cap_uf:
                    bad.append(f"{ref} {v} in {fp}: a {d:g}x{ln:g} mm can holds ~{cap_uf:.0f}uF at {vr:g}V; pick a bigger can or parallel parts")
        elif ref.startswith("L"):
            m = re.search(r"L_(\d{4})", fp)
            if m and m.group(1) in IND_MAX_A:
                i = max((nc.get(n, 0) for _, _, _, n in p["pads"]), default=0)
                if i > IND_MAX_A[m.group(1)]:
                    bad.append(f"{ref} carries ~{i:.1f}A but {fp} is rated ~{IND_MAX_A[m.group(1)]:g}A; use a power inductor footprint")
    return bad


def silk_missing(b: dict) -> list[str]:
    return [r for r, p in b["parts"].items() if r and not p["silk"]]


def hotloop(b: dict) -> tuple[float, list[str]]:
    """For each switching regulator (IC whose pad shares a net with an inductor pad): max pad distance from the IC switch/supply pins to
    the inductor, the catch diode on the switch net and the nearest input-side capacitor. Returns (max_mm, offenders)."""
    P = b["parts"]; worst = 0.0; off = []
    nets: dict = {}
    for ref, p in P.items():
        for num, x, y, n in p["pads"]:
            if n:
                nets.setdefault(n, []).append((ref, x, y))
    d = lambda a, c: math.hypot(a[1] - c[1], a[2] - c[2])
    for lref in [r for r in P if r.startswith("L")]:
        for _, lx, ly, sw in P[lref]["pads"]:
            ics = [m for m in nets.get(sw, []) if m[0].startswith("U")] if sw else []
            for ic in ics:
                uref = ic[0]
                dist = {"inductor": min(d(ic, m) for m in nets[sw] if m[0] == lref)}
                dio = [d(ic, m) for m in nets[sw] if m[0].startswith("D")]
                if dio:
                    dist["diode"] = min(dio)
                ups = [q for q in P[uref]["pads"] if q[3] and q[3] != sw and POWER_NET.match(q[3]) and not re.match(r"(P?GND|VSS)", q[3], re.I)]
                best = []
                for q in ups:
                    cs = [d(("", q[1], q[2]), m) for m in nets.get(q[3], []) if m[0].startswith("C")]
                    if cs:
                        best.append(min(cs))
                if best:
                    dist["input cap"] = min(best)
                for k, v in dist.items():
                    worst = max(worst, v)
                    if v > HOTLOOP_MAX_MM:
                        off.append(f"{uref}: {k} is {v:.1f} mm from the IC switch/supply pin (max {HOTLOOP_MAX_MM:g}); move it next to {uref}")
    return round(worst, 2), sorted(set(off))


def audit(pcb: Path, net_currents: dict | None = None, rise_c=10.0, oz=1.0, default_a=DEFAULT_A):
    """-> (measurements, fix hints). Metrics: pcb:min_power_trace_margin, pcb:footprint_value_bad, pcb:silk_ref_missing, pcb:hotloop_max_mm."""
    b = load(pcb)
    mg, short = trace_margin(b, net_currents, rise_c, oz, default_a)
    fv = footprint_value_bad(b, net_currents)
    sm = silk_missing(b)
    hl, off = hotloop(b)
    fixes = [f"widen {n} to >= {need:.2f} mm (now {w:.2f} mm)" for n, (w, need) in short.items()] + fv + \
            ([f"add silkscreen reference designators (F.SilkS) for: {', '.join(sm[:12])}"] if sm else []) + off
    src = "pcbaudit on the .kicad_pcb (IPC-2221 external, rules of thumb)"
    ms = [Measurement("pcb:min_power_trace_margin", mg, Evidence.CALCULATED, src + f"; ratio of narrowest power segment to required width, short nets {sorted(short)}"),
          Measurement("pcb:footprint_value_bad", float(len(fv)), Evidence.CALCULATED, src + "; " + "; ".join(fv)[:300]),
          Measurement("pcb:silk_ref_missing", float(len(sm)), Evidence.CALCULATED, src + f"; no silk ref on {sm[:12]}"),
          Measurement("pcb:hotloop_max_mm", hl, Evidence.CALCULATED, src + "; " + "; ".join(off)[:300])]
    return ms, fixes
