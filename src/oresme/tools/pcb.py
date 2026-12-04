"""Circuit DSL -> KiCad 10 .kicad_pcb: real library footprints, nets from the DSL, rectangular Edge.Cuts, connectivity-driven rotated
placement, a 2-layer Manhattan A* router and a B.Cu ground pour. No claim beyond what `kicad-cli pcb drc` (default rules) reports."""
from __future__ import annotations

import heapq
import math
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

from . import parts as catalogue
from .circuit import Circuit
from .kicad import KICAD_CLI, KICAD_DATA, run_drc
from .sexpr import parse

FPDIR = KICAD_DATA / "footprints"
HDR = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
SMD = {"Device:R": "Resistor_SMD:R_0805_2012Metric", "Device:C": "Capacitor_SMD:C_0805_2012Metric",
       "Device:L": "Inductor_SMD:L_0805_2012Metric", "Device:LED": "LED_SMD:LED_0805_2012Metric",
       "Device:D": "Diode_SMD:D_SOD-123"}
THT = {"Device:R": "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal",
       "Device:C": "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm",
       "Device:L": "Inductor_THT:L_Axial_L5.3mm_D2.2mm_P7.62mm_Horizontal_Vishay_IM-1",
       "Device:LED": "LED_THT:LED_D5.0mm", "Device:D": "Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal"}
COMMON = {"Simulation_SPICE:VDC": HDR, "Simulation_SPICE:VSIN": HDR, "Simulation_SPICE:IDC": HDR,
          "Transistor_BJT:Q_NPN_EBC": "Package_TO_SOT_THT:TO-92_Inline", "Transistor_BJT:Q_PNP_EBC": "Package_TO_SOT_THT:TO-92_Inline",
          "Simulation_SPICE:OPAMP": "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"}
# schematic pin number -> footprint pad number where they differ (op-amp 1=+in 2=-in 3=V+ 4=V- 5=out on a generic single SOIC-8 pinout)
PADMAP = {"Simulation_SPICE:OPAMP": {"1": "3", "2": "2", "3": "7", "4": "4", "5": "6"}}
OPAMP_DIP = "Package_DIP:DIP-8_W7.62mm"
W, CLR, VIA, DRILL, PITCH = 0.25, 0.2, 0.6, 0.3, 0.25     # KiCad default netclass rules; grid pitch of the router


def _id() -> str:
    return str(uuid.uuid4())


def footprint_for(lib: str, tht: bool = False) -> str:
    if lib == "Simulation_SPICE:OPAMP" and tht:
        return OPAMP_DIP
    return (THT if tht else SMD).get(lib) or COMMON[lib]


@dataclass
class Pad:
    ref: str
    num: str
    x: float
    y: float
    hw: float
    hh: float
    tht: bool
    net: str | None


def _block_end(s: str, i: int) -> int:
    d = 0
    while True:
        c = s[i]
        if c == '"':
            i = s.index('"', i + 1)
            while s[i - 1] == "\\":
                i = s.index('"', i + 1)
        elif c == "(":
            d += 1
        elif c == ")":
            d -= 1
            if d == 0:
                return i + 1
        i += 1


MIN_RING = 0.15          # mm: pad copper beyond the drill on every side (KiCad default minimum annular width is 0.1)
REF_LAYER = "F.Fab"      # module default; build_pcb(silk_refs=True) switches to F.SilkS (E-PCB-8 gate; agent layout tool does this, DRC retries add spacing if silk collides)
GROUNDS = ("GND", "AGND", "PGND", "DGND", "GNDA", "GNDD", "VSS", "0")
_FPCACHE: dict = {}


def _fix_rings(txt: str) -> str:
    """Enlarge through-hole pads whose library annular ring is below MIN_RING (e.g. TO-220-5: 1.275 mm pad, 1.1 mm drill)."""
    out, i = [], 0
    for m in re.finditer(r'\n\t\(pad "([^"]*)" thru_hole', txt):
        if m.start() < i:
            continue
        end = _block_end(txt, m.start() + 2)
        blk = txt[m.start():end]
        d = re.search(r"\(drill (?:oval )?([\d.]+)(?: ([\d.]+))?\)", blk)
        sz = re.search(r"\(size ([\d.]+) ([\d.]+)\)", blk)
        if d and sz:
            drill = min(float(d.group(1)), float(d.group(2) or d.group(1)))
            need = math.ceil((drill + 2 * MIN_RING) * 100 - 1e-9) / 100
            w, h = float(sz.group(1)), float(sz.group(2))
            if min(w, h) < need - 1e-9:
                blk = blk.replace(sz.group(0), f"(size {max(w, need):g} {max(h, need):g})", 1)
        out.append(txt[i:m.start()]); out.append(blk)
        i = end
    out.append(txt[i:])
    return "".join(out)


def load_footprint(fp: str):
    """(text, pads[(num,x,y,hw,hh,tht)], bbox(xmin,ymin,xmax,ymax)) of a library footprint, origin-relative. Library pads whose
    annular ring is below MIN_RING are enlarged in the text and the returned geometry."""
    if fp in _FPCACHE:
        return _FPCACHE[fp]
    lib, name = fp.split(":")
    txt = _fix_rings((FPDIR / f"{lib}.pretty" / f"{name}.kicad_mod").read_text())
    tree = parse(txt)
    pads, cy = [], []
    for n in tree:
        if not isinstance(n, list):
            continue
        if n[0] == "pad":
            lay = next((c for c in n if isinstance(c, list) and c[0] == "layers"), [])
            if not any("Cu" in str(x) for x in lay[1:]):
                continue          # paste / mask-only apertures carry no copper
            at = next(c for c in n if isinstance(c, list) and c[0] == "at")
            sz = next(c for c in n if isinstance(c, list) and c[0] == "size")
            rot = float(at[3]) if len(at) > 3 else 0.0
            w, h = float(sz[1]), float(sz[2])
            if round(rot) % 180 == 90:
                w, h = h, w
            pads.append((n[1], float(at[1]), float(at[2]), w / 2, h / 2, n[2] == "thru_hole"))
        elif n[0].startswith("fp_") and any(isinstance(c, list) and c[0] == "layer" and c[1] == "F.CrtYd" for c in n):
            if n[0] == "fp_circle":
                ce = next(c for c in n if isinstance(c, list) and c[0] == "center")
                en = next(c for c in n if isinstance(c, list) and c[0] == "end")
                cx, cyy = float(ce[1]), float(ce[2])
                r = math.hypot(float(en[1]) - cx, float(en[2]) - cyy)
                cy += [(cx - r, cyy - r), (cx + r, cyy + r)]
            else:
                cy += list(_walk_xy(n))
    pts = cy or [(x - hw, y - hh) for _, x, y, hw, hh, _ in pads] + [(x + hw, y + hh) for _, x, y, hw, hh, _ in pads]
    pts += [(x - hw, y - hh) for _, x, y, hw, hh, _ in pads] + [(x + hw, y + hh) for _, x, y, hw, hh, _ in pads]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    _FPCACHE[fp] = (txt, pads, (min(xs), min(ys), max(xs), max(ys)))
    return _FPCACHE[fp]


def _walk_xy(n):
    if isinstance(n, list):
        if n and n[0] in ("start", "end", "xy", "center", "mid") and len(n) >= 3:
            try:
                yield float(n[1]), float(n[2])
            except ValueError:
                pass
        for c in n:
            yield from _walk_xy(c)


def _rot(x, y, r):
    """KiCad rotation of a footprint-relative point by r degrees (CCW on screen, y down): 90 -> (y, -x)."""
    return ((x, y), (y, -x), (-x, -y), (-y, x))[(r // 90) % 4]


def rotated(entry, r):
    """(pads[(num,dx,dy,hw,hh,tht)], bbox) of a load_footprint entry rotated by r in {0,90,180,270}."""
    _, pads, (x0, y0, x1, y1) = entry
    out = []
    for num, x, y, hw, hh, th in pads:
        dx, dy = _rot(x, y, r)
        out.append((num, dx, dy, hh, hw, th) if r % 180 else (num, dx, dy, hw, hh, th))
    cs = [_rot(x, y, r) for x in (x0, x1) for y in (y0, y1)]
    return out, (min(c[0] for c in cs), min(c[1] for c in cs), max(c[0] for c in cs), max(c[1] for c in cs))


def _place_text(txt: str, fp: str, ref: str, value: str, x: float, y: float, nets: dict[str, str], rot: int = 0, label=None) -> str:
    """Library footprint text -> board instance: placed (and rotated), referenced, pads assigned to nets."""
    txt = txt.replace(f'(footprint "{fp.split(":")[1]}"', f'(footprint "{fp}"', 1)
    at = f"(at {x:.4f} {y:.4f}{f' {rot}' if rot else ''})"
    txt = txt.replace('\n\t(layer "F.Cu")', f'\n\t(layer "F.Cu")\n\t(uuid "{_id()}")\n\t{at}', 1)
    txt = txt.replace('(property "Reference" "REF**"', f'(property "Reference" "{ref}"', 1)
    txt = re.sub(r'(\(property "Reference" "[^"]*"[^()]*(?:\([^()]*\)[^()]*)*?)\(layer "F\.SilkS"\)',
                 lambda m: m.group(1) + f'(layer "{REF_LAYER}")', txt, count=1)
    if REF_LAYER.endswith("SilkS"):      # small reference text so it rarely collides with pads/neighbours (silk DRC)
        txt = re.sub(r'(\(property "Reference" "[^"]*"\s*\(at [-\d.]+ )([-\d.]+)([^()]*\)\s*\(layer "F\.SilkS"\)(?:(?!\(property).)*?\(size )1 1(\)\s*\(thickness )0\.15',
                     lambda m: f"{m.group(1)}{float(m.group(2)) * 1.15:g}{m.group(3)}0.8 0.8{m.group(4)}0.12", txt, count=1, flags=re.S)
    if REF_LAYER.endswith("SilkS"):      # reference text just outside the part's (rotated) courtyard, on top, horizontal, so it never sits on the part's own silk/pads
        ly = rotated(load_footprint(fp), rot)[1][1] - 0.85
        lx, lyy = _rot(0.0, ly, (360 - rot) % 360)
        if label is not None:      # free-space seat chosen by _label_offsets (board-frame offset from the footprint origin)
            lx, lyy = _rot(label[0], label[1], (360 - rot) % 360)
        txt = re.sub(r'(\(property "Reference" "[^"]*"\s*)\(at [-\d.]+ [-\d.]+(?: [-\d.]+)?\)', lambda m: f"{m.group(1)}(at {lx:.3f} {lyy:.3f})", txt, count=1)
    esc = value.replace("\\", "\\\\").replace('"', "'")
    txt = re.sub(r'\(property "Value" "[^"]*"', lambda m: f'(property "Value" "{esc}"', txt, count=1)
    out, i = [], 0
    for m in re.finditer(r'\n\t\(pad "([^"]*)"', txt):
        if m.start() < i:
            continue
        end = _block_end(txt, m.start() + 2)
        blk = txt[i:end - 1]
        if rot:      # a board file stores the pad angle including the footprint angle
            def bump(mm):
                a = float(mm.group(3) or 0) + rot
                return f"(at {mm.group(1)} {mm.group(2)} {a:g})"
            head, pad = blk[:m.start() - i], blk[m.start() - i:]
            blk = head + re.sub(r"\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", bump, pad, count=1)
        out.append(blk)
        net = nets.get(m.group(1))
        out.append(f'\t(net "{net}")\n\t' if net else "")
        out.append(f'\t(uuid "{_id()}")\n\t')
        i = end - 1
    out.append(txt[i:])
    return "".join(out)


def _is_conn(p: dict, fp: str) -> bool:
    return catalogue.part_kind(p) in ("conn", "mcu") or fp.startswith("Connector")


def ground_net(c: Circuit) -> str | None:
    """The net that gets the copper pour: a ground-named net with at least two pins (GND preferred)."""
    cand = [n for n, pins in c.nets.items() if n.upper() in GROUNDS and len(pins) > 1]
    return next((n for n in cand if n.upper() == "GND"), cand[0] if cand else None)


def supply_pad(p: dict) -> str | None:
    """Pad number of an IC's main supply pin (vcc / vdd / in / vm role), None for non-ICs."""
    info = catalogue.PARTS.get(p["lib"]) or {}
    if not info.get("ic"):
        return None
    ro = info.get("roles", {})
    role = next((r for r in ("vcc", "vdd", "in", "vm") if r in ro), None)
    if role is None:
        return None
    pm = {**PADMAP.get(p["lib"], {}), **info.get("padmap", {})}
    return pm.get(ro[role], ro[role])


class Placer:
    """Connectivity-driven constructive placement + local improvement on a courtyard-aware continuous plane.
    Cost = weighted half-perimeter wirelength (ground pour net nearly free, high-current nets heavy), decoupling-capacitor
    distance to IC supply pads, and layout perimeter. Parts take rotations 0/90/180/270; origins snap to SNAP mm; courtyards
    keep `gap` mm apart; connectors are confined to the outside of the rest of the layout, i.e. the board edge."""
    SNAP = 0.25
    LAM = 2.0
    HOTW = 20.0
    FIRST_ROT = 0      # rotation of the first-placed part (the regulator); layout_board(first_rots=...) tries several
    ORDER = "cLD"      # placement order of a regulator's hot-loop partners: input cap, inductor, diode ("L" = inductor, "D" = diode)

    def __init__(self, c: Circuit, parts, fps, lib, padnet, gap, net_currents=None, gnd=None):
        self.parts, self.fps, self.lib, self.padnet, self.gap = parts, fps, lib, padnet, gap
        self.refs = [p["ref"] for p in parts]
        self.conn = {p["ref"] for p in parts if _is_conn(p, fps[p["ref"]])}
        self.geo = {(r, k): rotated(lib[r], k) for r in self.refs for k in (0, 90, 180, 270)}
        self.netpts: dict = {}     # (ref, rot) -> {net: [(dx,dy)]}
        for (r, k), (pads, _) in self.geo.items():
            d: dict = {}
            for num, dx, dy, *_ in pads:
                n = padnet[r].get(num)
                if n:
                    d.setdefault(n, []).append((dx, dy))
            self.netpts[(r, k)] = d
        self.nets_of = {r: {n for n in padnet[r].values()} for r in self.refs}
        self.refs_of: dict = {}
        for r in self.refs:
            for n in self.nets_of[r]:
                self.refs_of.setdefault(n, []).append(r)
        nc = net_currents or {}
        self.w = {n: (0.15 if n == gnd else 1.0 + 2.0 * (n in nc)) for n in self.refs_of}
        self.pairs = []   # decoupling: (cap ref, ic ref, net, ic supply pad)
        for p in parts:
            sp = supply_pad(p)
            if sp is None:
                continue
            net = padnet[p["ref"]].get(sp)
            if not net or net == gnd:
                continue
            for q in parts:
                if q["ref"] != p["ref"] and q["lib"] in ("Device:C", "Device:C_Polarized") and net in self.nets_of[q["ref"]]:
                    self.pairs.append((q["ref"], p["ref"], net, sp))
        self.clusters: dict = {}   # switching regulator ref -> [partner refs]: catch diode, inductor, input cap(s), output cap(s)
        self.hot = []              # (partner, ic, net, ic pad) pulled hard to the regulator's switch/supply pins (hot loop)
        ispart = lambda r, libs: next(q for q in parts if q["ref"] == r)["lib"] in libs
        for p in parts:
            u = p["ref"]
            if not (catalogue.PARTS.get(p["lib"]) or {}).get("ic"):
                continue
            for num, sw in padnet[u].items():
                ls = [r for r in self.refs_of.get(sw, []) if r != u and ispart(r, ("Device:L", "Device:L_Iron", "Device:L_Core_Iron", "Device:L_Ferrite"))] or \
                     [r for r in self.refs_of.get(sw, []) if r != u and ispart(r, ("Device:L", "Device:L_Iron", "Device:L_Core_Iron", "Device:L_Ferrite")) or r != u and next(q for q in parts if q["ref"] == r)["ref"].startswith("L")]
                if not ls or sw == gnd:
                    continue
                cl = self.clusters.setdefault(u, [])
                for r in sorted(self.refs_of[sw], key=lambda r_: r_.startswith("L") != (self.ORDER.index("L") < self.ORDER.index("D"))):
                    if r != u and r not in cl and (r.startswith("L") or r.startswith("D") or ispart(r, ("Device:D", "Device:D_Schottky"))):
                        cl.append(r); self.hot.append((r, u, sw, num))
                for q in parts:
                    if q["ref"] not in cl and q["ref"] != u and not any(q["ref"] in v for v in self.clusters.values()) and q["lib"] in ("Device:C", "Device:C_Polarized"):
                        qn = self.nets_of[q["ref"]]
                        outs = {n for l_ in ls for n in self.nets_of[l_] if n != sw}
                        ins = {n for n in self.nets_of[u] if n != sw and n != gnd and n != padnet[u].get(num)} - outs
                        if qn & outs or qn & {n for n in ins if "VIN" in n.upper() or n in self.nets_of[u] and padnet[u].get(supply_pad(p)) == n}:
                            cl.append(q["ref"])
                            sp_ = supply_pad(p)
                            if qn & outs:
                                lo = next(l_ for l_ in ls if qn & self.nets_of[l_])
                                self.hot.append((q["ref"], lo, next(iter(qn & outs)), next(k for k, v in padnet[lo].items() if v in qn)))
                            elif sp_:
                                self.hot.append((q["ref"], u, padnet[u][sp_], sp_))
        self.pos: dict = {}      # ref -> (x, y, rot)
        self.cer = {p["ref"]: p["lib"] == "Device:C" for p in parts}      # ceramic input caps are pulled hardest to the regulator supply pad
        self.side: dict = {}     # connector ref -> -1 (input side, left) / +1 (output side, right): signal flow left to right
        self.flip = False
        by_ref = {q["ref"]: q for q in parts}
        for u, cl in self.clusters.items():
            sp_ = supply_pad(by_ref[u])
            ins = {padnet[u].get(sp_)} - {None, gnd}
            outs = {n for l_ in cl if l_.startswith("L") for n in self.nets_of[l_]} - self.nets_of[u] - {gnd}
            for cref in self.conn:
                if self.nets_of[cref] & ins and not self.nets_of[cref] & outs:
                    self.side[cref] = -1
                elif self.nets_of[cref] & outs and not self.nets_of[cref] & ins:
                    self.side[cref] = 1
        if not ({-1, 1} <= set(self.side.values())):
            self.side = {}

    def rect(self, ref, x, y, k):
        b = self.geo[(ref, k)][1]
        return (x + b[0], y + b[1], x + b[2], y + b[3])

    def _pts(self, ref, net, pos=None):
        x, y, k = pos or self.pos[ref]
        return [(x + dx, y + dy) for dx, dy in self.netpts[(ref, k)].get(net, ())]

    def cost(self, ref, cand, skip=()):
        x, y, k = cand
        tot = 0.0
        for n in self.nets_of[ref]:
            pts = self._pts(ref, n, cand)
            for r in self.refs_of[n]:
                if r != ref and r in self.pos and r not in skip:
                    pts += self._pts(r, n)
            if len(pts) > 1:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                tot += self.w[n] * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
        for cr, ir, n, sp, wt in [(*q, 3.0) for q in self.pairs] + [(*q, self.HOTW * (2.5 if self.cer.get(q[0]) and q[1] in self.clusters else 1.0)) for q in self.hot]:
            if ref not in (cr, ir):
                continue
            o = ir if ref == cr else cr
            if o not in self.pos or o in skip:
                continue
            pc, pi = (cand if ref == cr else self.pos[cr]), (cand if ref == ir else self.pos[ir])
            a = self._pts(cr, n, pc)
            b = [(pi[0] + dx, pi[1] + dy) for num, dx, dy, *_ in self.geo[(ir, pi[2])][0] if num == sp]
            if a and b:
                tot += wt * min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p in a for q in b)
        rs = [self.rect(r, *self.pos[r][:2], self.pos[r][2]) for r in self.pos if r != ref and r not in skip] + [self.rect(ref, x, y, k)]
        tot += self.LAM * ((max(r[2] for r in rs) - min(r[0] for r in rs)) + (max(r[3] for r in rs) - min(r[1] for r in rs)))
        return tot

    def _free(self, ref, cand, skip=()):
        a = self.rect(ref, *cand[:2], cand[2])
        g = self.gap - 1e-6
        for r, (x, y, k) in self.pos.items():
            if r == ref or r in skip:
                continue
            b = self.rect(r, x, y, k)
            if a[0] < b[2] + g and b[0] < a[2] + g and a[1] < b[3] + g and b[1] < a[3] + g:
                return False
        return True

    def _cands(self, ref, near, skip=()):
        S, g, out = self.SNAP, self.gap, []
        up = lambda v: math.ceil(v / S - 1e-9) * S
        dn = lambda v: math.floor(v / S + 1e-9) * S
        for k in (0, 90, 180, 270):
            bx0, by0, bx1, by1 = self.geo[(ref, k)][1]
            w, h = bx1 - bx0, by1 - by0
            for n in near:
                nx, ny, nk = self.pos[n]
                r0, r1, r2, r3 = self.rect(n, nx, ny, nk)
                step = 1.0
                ts = [r1 - h + t * step for t in range(int((r3 - r1 + h) / step) + 1)] + [r1, r3 - h]
                for t in ts:
                    oy = round((t - by0) / S) * S
                    out.append((up(r2 + g - bx0), oy, k)); out.append((dn(r0 - g - bx1), oy, k))
                ts = [r0 - w + t * step for t in range(int((r2 - r0 + w) / step) + 1)] + [r0, r2 - w]
                for t in ts:
                    ox = round((t - bx0) / S) * S
                    out.append((ox, up(r3 + g - by0), k)); out.append((ox, dn(r1 - g - by1), k))
        return out

    def _edge_ok(self, ref, cand, skip=()):
        """Connector rule: the part lies wholly outside the bounding box of the non-connector parts."""
        core = [self.rect(r, *self.pos[r][:2], self.pos[r][2]) for r in self.pos if r not in self.conn and r != ref and r not in skip]
        if not core:
            return True
        a = self.rect(ref, *cand[:2], cand[2])
        if ref in self.side:      # input connector on the left edge, output on the right (or mirrored when self.flip)
            return a[2] <= min(c[0] for c in core) + 1e-6 if (self.side[ref] < 0) != self.flip else a[0] >= max(c[2] for c in core) - 1e-6
        return a[0] >= max(c[2] for c in core) - 1e-6 or a[2] <= min(c[0] for c in core) + 1e-6 or \
            a[1] >= max(c[3] for c in core) - 1e-6 or a[3] <= min(c[1] for c in core) + 1e-6

    def best(self, ref, skip=()):
        placed = [r for r in self.pos if r != ref and r not in skip]
        shared = [r for r in placed if self.nets_of[r] & self.nets_of[ref]]
        near = (shared or placed)[:16]
        isconn = ref in self.conn
        if isconn:
            near = placed
        cands = self._cands(ref, near, skip)
        for cr, ir, n, sp, *_ in [(*q, 0) for q in self.hot]:      # hot-loop partner: also try seats that land its pad on the regulator pin
            if ref != cr or ir not in self.pos or ir in skip:
                continue
            ix, iy, ik = self.pos[ir]
            tgt = [(ix + dx, iy + dy) for num, dx, dy, *_ in self.geo[(ir, ik)][0] if num == sp]
            for k in (0, 90, 180, 270):
                for dx, dy in self.netpts[(ref, k)].get(n, ()):
                    for tx, ty in tgt:
                        for gx in range(-12, 13):
                            for gy in range(-12, 13):
                                cands.append((round((tx - dx + gx * 0.75) / self.SNAP) * self.SNAP, round((ty - dy + gy * 0.75) / self.SNAP) * self.SNAP, k))
        best, bc = None, 1e18
        seen = set()
        for cand in cands:
            if cand in seen:
                continue
            seen.add(cand)
            if not self._free(ref, cand, skip) or (isconn and not self._edge_ok(ref, cand, skip)):
                continue
            cc = self.cost(ref, cand, skip)
            if cc < bc - 1e-9:
                best, bc = cand, cc
        return best, bc

    def run(self):
        if not self.side:
            return self._run1()
        res = []
        for flip in (False, True):
            self.flip, self.pos = flip, {}
            pos = self._run1()
            res.append((self._routed_est(pos) + 50 * self._hot_excess(list(pos)), flip, dict(pos)))
        _, flip, pos = min(res, key=lambda t: t[0])
        self.flip = False
        if flip:      # whole-layout 180 degree turn: the input connector ends up on the left
            pos = {r: (-x, -y, (k + 180) % 360) for r, (x, y, k) in pos.items()}
        self.pos = pos
        return pos

    def _routed_est(self, pos):
        """Estimated routed length: Manhattan minimum spanning tree per net over absolute pad points, high-current nets weighted by self.w."""
        tot = 0.0
        for n, refs in self.refs_of.items():
            pts = [(pos[r][0] + dx, pos[r][1] + dy) for r in refs if r in pos for dx, dy in self.netpts[(r, pos[r][2])].get(n, ())]
            if len(pts) < 2:
                continue
            seen, d = {0}, {i: abs(pts[i][0] - pts[0][0]) + abs(pts[i][1] - pts[0][1]) for i in range(1, len(pts))}
            while d:
                j = min(d, key=d.get)
                tot += self.w[n] * d.pop(j)
                for i in d:
                    d[i] = min(d[i], abs(pts[i][0] - pts[j][0]) + abs(pts[i][1] - pts[j][1]))
        return tot

    def _run1(self):
        order = self._order()
        seq = []                                  # each switching regulator is followed at once by its hot-loop cluster
        for r in order:
            if r not in seq:
                seq.append(r)
                kind = lambda m: "c" if m.startswith("C") and self.nets_of[m] & self.nets_of[r] else m[0] if m[0] in "LD" else "o"
                rank = lambda m: (self.ORDER + "o").index(kind(m))
                seq += sorted([m for m in self.clusters.get(r, []) if m not in seq and m not in self.conn], key=rank)
        order = seq
        first = order[0]
        self.pos[first] = (0.0, 0.0, self.FIRST_ROT)
        for r in order[1:]:
            cand, _ = self.best(r)
            if cand is None:      # cannot happen on an unbounded plane, but never leave a part unplaced
                bx = max(self.rect(q, *self.pos[q][:2], self.pos[q][2])[2] for q in self.pos)
                cand = (bx + self.gap + 1, 0.0, 0)
            self.pos[r] = cand
        for _ in range(4):         # local improvement: re-seat each part given all the others
            moved = False
            for r in sorted(self.refs, key=lambda q: -len(self.nets_of[q])):
                cur = self.pos[r]
                if r == first and len(self.refs) > 1 and r not in self.conn:
                    pass
                del self.pos[r]
                cc = self.cost(r, cur)
                cand, bc = self.best(r)
                self.pos[r] = cand if cand is not None and bc < cc - 1e-6 else cur
                moved |= self.pos[r] != cur
            if not moved:
                break
        if REFINE: self._refine_clusters()
        for r in self.side:        # slide each side connector in towards the core (no floating connectors far from the board body)
            x, y, k = self.pos[r]
            dx = self.SNAP * (1 if (self.side[r] < 0) != self.flip else -1)
            del self.pos[r]
            while self._free(r, (x + dx, y, k)) and self._edge_ok(r, (x + dx, y, k)):
                x += dx
            self.pos[r] = (x, y, k)
        return self.pos

    def _hot_excess(self, refs):
        tot = 0.0
        for cr, ir, n, sp in self.hot + self.pairs:
            if cr in refs or ir in refs:
                a, b = self._pts(cr, n), [(self.pos[ir][0] + dx, self.pos[ir][1] + dy) for num, dx, dy, *_ in self.geo[(ir, self.pos[ir][2])][0] if num == sp]
                tot += max(0.0, min(math.hypot(p[0] - q[0], p[1] - q[1]) for p in a for q in b) - 5.0)
        return tot

    def _refine_clusters(self):
        """Re-place each regulator's hot-loop partners in every order (and every regulator rotation); keep the arrangement with the least hot-loop excess, then lowest cost."""
        import itertools
        for u, members in self.clusters.items():
            group = [u] + members
            base = dict(self.pos)
            best = (self._hot_excess(group), self.cost(u, self.pos[u]), dict(self.pos))
            for k in (base[u][2], *[r_ for r_ in (0, 90, 180, 270) if r_ != base[u][2]]):
                for perm in itertools.islice(itertools.permutations(members), 8):
                    self.pos = dict(base)
                    for m in members:
                        self.pos.pop(m, None)
                    x, y, _ = base[u]
                    if not self._free(u, (x, y, k)):
                        continue
                    self.pos[u] = (x, y, k)
                    ok = True
                    for m in perm:
                        cand, _ = self.best(m)
                        if cand is None:
                            ok = False; break
                        self.pos[m] = cand
                    if ok:
                        key = (self._hot_excess(group), self.cost(u, self.pos[u]), dict(self.pos))
                        if key[:2] < best[:2]:
                            best = key
            self.pos = best[2]

    def _order(self):
        area = {r: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(self.geo[(r, 0)][1]) for r in self.refs}
        core = [r for r in self.refs if r not in self.conn] or list(self.refs)
        first = max(core, key=lambda r: (len(self.padnet[r]), area[r]))
        order, left = [first], [r for r in core if r != first]
        done = set(self.nets_of[first])
        while left:
            nxt = max(left, key=lambda r: (sum(self.w[n] for n in self.nets_of[r] & done), area[r]))
            order.append(nxt); left.remove(nxt); done |= self.nets_of[nxt]
        conns = [r for r in self.refs if r in self.conn and r != first]
        conns.sort(key=lambda r: -sum(self.w[n] for n in self.nets_of[r] & done))
        return order + conns


def _order(c: Circuit) -> list[dict]:
    """Deterministic: start with the first part, then repeatedly the part sharing most nets with those already placed."""
    nets_of = {p["ref"]: {n for n, pins in c.nets.items() for pr in pins if pr.split(".")[0] == p["ref"]} for p in c.parts}
    left, order = list(c.parts), []
    while left:
        done = set().union(*(nets_of[o["ref"]] for o in order)) if order else set()
        nxt = max(left, key=lambda p: (len(nets_of[p["ref"]] & done), -left.index(p)))
        order.append(nxt)
        left.remove(nxt)
    return order


class Router:
    """2-layer grid A* (Manhattan moves, vias), nets routed one at a time; obstacles are inflated onto the grid so a
    legal cell centre already satisfies default clearance. Ground-pour mode: pads of the pour net are only joined to the
    B.Cu pour by a short stub and a via (through-hole pads touch the pour directly)."""
    def __init__(self, box, pads: list[Pad], bpen: float = 1.3, viacost: float = 14.0):
        self.x0, self.y0, self.x1, self.y1 = box
        self.nx, self.ny = int((self.x1 - self.x0) / PITCH) + 1, int((self.y1 - self.y0) / PITCH) + 1
        self.pads = pads
        self.ids = {n: k for k, n in enumerate(sorted({p.net for p in pads if p.net}))}
        self.nex = 0
        self.neckw: dict = {}      # net -> neck width (mm) used within NECK of its own pads
        self.ex = 0          # extra half-width in grid cells for the net being routed (wide power traces)
        self.viacells: dict = {}      # net id -> cells holding one of its vias (same-net vias must keep the hole-to-hole distance too)
        self.neck: set = set()      # grid cells within NECK mm of a pad of the net being routed: routed at minimum width there
        self.bpen, self.viacost = bpen, viacost

    def xy(self, i, j): return self.x0 + i * PITCH, self.y0 + j * PITCH

    def cell(self, x, y): return round((x - self.x0) / PITCH), round((y - self.y0) / PITCH)

    def _cells(self, xa, ya, xb, yb):
        for i in range(max(0, math.ceil((xa - self.x0) / PITCH - 1e-9)), min(self.nx - 1, math.floor((xb - self.x0) / PITCH + 1e-9)) + 1):
            for j in range(max(0, math.ceil((ya - self.y0) / PITCH - 1e-9)), min(self.ny - 1, math.floor((yb - self.y0) / PITCH + 1e-9)) + 1):
                yield i, j

    def _mark(self, m, layer, i, j, owner):
        k = (layer, i, j)
        o = m.get(k)
        m[k] = owner if o is None or o == owner else -1

    def _paint_pad(self, p: Pad, owner: int):
        for m, r, own in ((self.T, W / 2 + CLR + 0.02, owner), (self.V, VIA / 2 + CLR + 0.02 + (0.2 if p.tht else 0), -1)):   # no vias in/near any pad
            for layer in ((0, 1) if p.tht else (0,)):
                for i, j in self._cells(p.x - p.hw - r, p.y - p.hh - r, p.x + p.hw + r, p.y + p.hh + r):
                    self._mark(m, layer, i, j, own)

    def _paint(self, layer, i, j, owner, kt, kv):
        for m, k in ((self.T, kt), (self.V, kv)):
            for di in range(-k, k + 1):
                for dj in range(-k, k + 1):
                    self._mark(m, layer, i + di, j + dj, owner)

    def setup(self):
        self.T, self.V = {}, {}
        self.viacells = {}
        for n, p in enumerate(self.pads):
            self._paint_pad(p, self.ids[p.net] if p.net else -2 - n)

    def ok(self, m, layer, i, j, net, edge):
        if not (0 <= i < self.nx and 0 <= j < self.ny):
            return False
        x, y = self.xy(i, j)
        if min(x - self.x0, self.x1 - x, y - self.y0, self.y1 - y) < edge:
            return False
        o = m.get((layer, i, j))
        if not (o is None or o == net):
            return False
        ex = self.nex if (i, j) in self.neck else self.ex          # circ1: wide power traces neck down to the minimum width near their own pads
        for di in range(-ex, ex + 1) if ex and m is self.T else ():
            for dj in range(-ex, ex + 1):
                oo = m.get((layer, i + di, j + dj))
                if oo is not None and oo != net:
                    return False
        return True

    def access(self, p: Pad):
        net = self.ids[p.net]
        out = []
        for layer in ((0, 1) if p.tht else (0,)):
            c = [(abs(self.xy(i, j)[0] - p.x) + abs(self.xy(i, j)[1] - p.y), layer, i, j)
                 for i, j in self._cells(p.x - p.hw + .15, p.y - p.hh + .15, p.x + p.hw - .15, p.y + p.hh - .15)
                 if self.ok(self.T, layer, i, j, net, 0)]
            out += [(l, i, j) for _, l, i, j in sorted(c)[:6]]
        return out

    def _stubs(self, pads, acc, covered):
        out = []
        for p, a in zip(pads, acc):      # stub from each pad centre into the grid cell its route used
            c = next((c for c in a if c in covered), None)
            if c is None:
                return None
            cx, cy = self.xy(c[1], c[2])
            if abs(cx - p.x) + abs(cy - p.y) > 1e-6:
                out.append(("seg", c[0], (p.x, p.y), (cx, cy)))
        return out

    def route_net(self, name: str, pads: list[Pad], width: float = W):
        """-> list of ('seg',layer,(x,y),(x,y)) / ('via',(x,y)), or None."""
        net = self.ids[name]
        self.ex = max(0, math.ceil((width - W) / 2 / PITCH - 1e-9))
        self.nex = max(0, math.ceil((self.neckw.get(name, W) - W) / 2 / PITCH - 1e-9)) if self.ex else 0
        self.neck = {c for p in pads for c in self._cells(p.x - NECK, p.y - NECK, p.x + NECK, p.y + NECK)} if self.ex else set()
        acc = [self.access(p) for p in pads]
        if not all(acc):
            return None
        tree = set(acc[0])
        todo = list(range(1, len(pads)))
        cells_used: list[tuple] = []     # paths as lists of (l,i,j)
        while todo:
            tgt = {c: k for k in todo for c in acc[k]}
            path = self._astar(net, tree, tgt)
            if path is None:
                return None
            hit = tgt[path[-1]]
            todo.remove(hit)
            tree |= set(path)
            cells_used.append(path)
            for l, i, j in path:
                e_ = self.nex if (i, j) in self.neck else self.ex
                self._paint(l, i, j, net, 1 + e_, 2 + e_)
            for a, b in zip(path, path[1:]):
                if a[0] != b[0]:
                    self._paint(a[0], a[1], a[2], net, 2, 3); self._paint(b[0], b[1], b[2], net, 2, 3)
                    self.viacells.setdefault(net, set()).add((a[1], a[2]))
        out, covered = [], {c for pth in cells_used for c in pth}
        for pth in cells_used:
            out += self._emit_path(pth)
        seen_v, uniq = set(), []
        for it in out:                      # a via reused by a second branch of the same net is emitted once
            if it[0] == "via":
                if it[1] in seen_v:
                    continue
                seen_v.add(it[1])
            uniq.append(it)
        out = uniq
        stubs = self._stubs(pads, acc, covered)
        return None if stubs is None else out + stubs

    def route_to_via(self, name: str, pad: Pad):
        """Pour mode: short stub + via from an SMD pad to the B.Cu pour. -> items or None."""
        net = self.ids[name]
        self.ex = 0
        acc = self.access(pad)
        if not acc:
            return None
        path = self._astar(net, set(acc), None, cap=8000)
        if path is None:
            return None
        for l, i, j in path:
            self._paint(l, i, j, net, 1, 2)
        i, j = path[-1][1], path[-1][2]
        self._paint(0, i, j, net, 2, 3); self._paint(1, i, j, net, 2, 3)
        out = self._emit_path(path)
        stubs = self._stubs([pad], [acc], set(path))
        return None if stubs is None else out + stubs

    def anchors_connected(self, anchors, gid: int) -> bool:
        """True when every (i, j) anchor lies in one connected region of free B.Cu (>= 2x2 cells wide, so the fill can pass)."""
        free = lambda i, j: 0 <= i < self.nx and 0 <= j < self.ny and self.T.get((1, i, j)) in (None, gid)
        blk = lambda i, j: free(i, j) and free(i + 1, j) and free(i, j + 1) and free(i + 1, j + 1)
        around = lambda a: [(a[0] + di, a[1] + dj) for di in (-1, 0) for dj in (-1, 0)]
        start = next((s for s in around(anchors[0]) if blk(*s)), None)
        if start is None:
            return False
        seen, stack = {start}, [start]
        while stack:
            i, j = stack.pop()
            for n in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if n not in seen and blk(*n):
                    seen.add(n); stack.append(n)
        return all(any(s in seen for s in around(a)) for a in anchors[1:])

    def _emit_path(self, pth):
        out, seg = [], [pth[0]]
        for a, b in zip(pth, pth[1:]):
            if b[0] != a[0]:
                out += self._emit(seg); seg = [b]
                out.append(("via", self.xy(a[1], a[2])))
            else:
                seg.append(b)
        return out + self._emit(seg)

    def _emit(self, cells):
        out, k = [], 0
        nk = lambda c: (c[1], c[2]) in self.neck
        while k < len(cells) - 1:
            a, m = cells[k], k + 1
            d = (cells[m][1] - a[1], cells[m][2] - a[2])
            st = nk(a) or nk(cells[m])
            while m + 1 < len(cells) and (cells[m + 1][1] - cells[m][1], cells[m + 1][2] - cells[m][2]) == d and (nk(cells[m]) or nk(cells[m + 1])) == st:
                m += 1
            out.append(("seg", a[0], self.xy(a[1], a[2]), self.xy(cells[m][1], cells[m][2]), not st and self.ex > 0))
            k = m
        return out

    def _astar(self, net, srcs, tgt, cap=None):
        """tgt: dict of goal cells, or None = any B.Cu cell (reached only through a via from the all-F.Cu sources)."""
        if tgt:
            ti, tj = [t[1] for t in tgt], [t[2] for t in tgt]
            ti0, ti1, tj0, tj1 = min(ti), max(ti), min(tj), max(tj)
            h = lambda l, i, j: max(ti0 - i, 0, i - ti1) + max(tj0 - j, 0, j - tj1)
        else:
            h = lambda l, i, j: 0
        best, par, heap, n, pops = {}, {}, [], 0, 0
        for s in sorted(srcs):
            best[s] = 0.0
            heapq.heappush(heap, (h(*s), n, 0.0, s)); n += 1
        while heap:
            _, _, g, cur = heapq.heappop(heap)
            if g > best.get(cur, 1e18):
                continue
            if (cur in tgt) if tgt else cur[0] == 1:
                path = [cur]
                while path[-1] in par:
                    path.append(par[path[-1]])
                return path[::-1]
            pops += 1
            if cap and pops > cap:
                return None
            l, i, j = cur
            nbrs = []
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                horiz = di != 0
                nbrs.append(((l, i + di, j + dj), (1.0 if horiz == (l == 0) else 1.5) * (self.bpen if l else 1.0)))
            nbrs.append(((1 - l, i, j), self.viacost))
            for nb, cost in nbrs:
                if not self.ok(self.T, nb[0], nb[1], nb[2], net, 0.75):
                    continue
                if nb[0] != l and not (self.ok(self.V, 0, i, j, net, 1.0) and self.ok(self.V, 1, i, j, net, 1.0)):
                    continue
                if nb[0] != l and any((vi, vj) != (i, j) and max(abs(vi - i), abs(vj - j)) <= 3 for vi, vj in self.viacells.get(net, ())):
                    continue
                ng = g + cost
                if ng < best.get(nb, 1e18):
                    best[nb], par[nb] = ng, cur
                    heapq.heappush(heap, (ng + h(*nb), n, ng, nb)); n += 1
        return None


def ipc2221_width_mm(i_amps: float, rise_c: float = 10.0, oz: float = 1.0, external: bool = True) -> float:
    """IPC-2221 minimum trace width: I = k dT^0.44 A^0.725 (A in mil^2; k 0.048 external / 0.024 internal), copper 1.378 mil per oz."""
    k = 0.048 if external else 0.024
    area_mil2 = (i_amps / (k * rise_c ** 0.44)) ** (1 / 0.725)
    return area_mil2 / (1.378 * oz) * 0.0254


REFINE = True
POWER_MIN_W = 1.0      # mm: net-class floor for power nets (VIN/VOUT/SW/+xV, or any net >= 0.5 A)


def power_classes(c: Circuit, net_currents: dict | None, gnd: str | None = None) -> dict:
    """Net classes: every power-named net (pcbaudit.POWER_NET) carries >= 1 A even when no simulated current is known."""
    from oresme.tools.pcbaudit import POWER_NET, DEFAULT_A
    nc = dict(net_currents or {})
    for n in c.nets:
        if n != gnd and POWER_NET.match(n) and not re.match(r"(P?GND|VSS)$", n, re.I) and nc.get(n, 0.0) < DEFAULT_A:
            nc[n] = DEFAULT_A
    return nc


NECK = 2.2     # mm: wide power traces narrow to the minimum width this close to their own pads (standard practice for short necks)
EXTRA_PADS = {"Connector:USB_C_Receptacle_PowerOnly_6P": {"A4": "A9", "B4": "B9", "A1": "A12", "B1": "B12"}}     # circ1
GAPS = (1.5, 2.5, 4.0, 6.0, 9.0)      # courtyard-to-courtyard spacing tried in turn (routing channels widen until every net routes)
TIME_BUDGET_S = 40.0


def build_pcb(c: Circuit, out: Path, tht: bool = False, title: str = "oresme", net_currents: dict | None = None, pour: bool = True, rise_c: float = 10.0, oz: float = 1.0, min_gap: float = 0.0, silk_refs: bool = False) -> dict:
    """Write `out` (.kicad_pcb). Returns {"footprints":{ref:fp}, "routed":bool, "failed_nets":[...], "size_mm":(w,h), "widths":{net:mm}, "pads":[...],
    "box", "placement":{ref:(x,y,rot)}, "tracks":[(net,layer,len_mm)], "vias":n, "pour":net|None}.
    net_currents {net: amps} (harness-known) widen those nets to the IPC-2221 width (10 C rise, 1 oz, external) and are routed first.
    pour=True gives the ground net a B.Cu copper pour (zone, filled in the file) joined to SMD pads by vias."""
    global REF_LAYER
    REF_LAYER = "F.SilkS" if silk_refs else "F.Fab"
    if any(p.get("bench") for p in c.parts):      # circ1: bench-only parts (test sources, dummy loads, stand-in sensors) are not on the board
        keep = {p["ref"] for p in c.parts if not p.get("bench")}
        d = {"parts": [{k: v for k, v in p.items() if not k.startswith("_")} for p in c.parts if p["ref"] in keep],
             "nets": {n: [x for x in pins if x.partition(".")[0] in keep] for n, pins in c.nets.items()},
             "power_flags": list(c.power_flags), "no_connect": [x for x in c.no_connect if x.partition(".")[0] in keep]}
        d["nets"] = {n: pins for n, pins in d["nets"].items() if pins}
        c = Circuit.from_json(d)
    parts = _order(c)
    fps = {p["ref"]: catalogue.footprint_for_part(p, tht) or footprint_for(p["lib"], tht) for p in parts}
    for p in parts:      # value-aware capacitor package (E-PCB-7): bulk values do not fit the default 0805
        if p["lib"] in ("Device:C", "Device:C_Polarized") and not tht:
            from oresme.tools.pcbaudit import parse_value
            uf = (parse_value(p.get("value", "")) or 0) * 1e6
            if uf > 47:
                fps[p["ref"]] = "Capacitor_SMD:CP_Elec_10x10" if uf > 750 else "Capacitor_SMD:CP_Elec_8x10" if uf > 450 else "Capacitor_SMD:CP_Elec_6.3x7.7" if uf > 320 else "Capacitor_SMD:CP_Elec_6.3x5.4"
            elif uf > 4:
                fps[p["ref"]] = "Capacitor_SMD:C_1206_3216Metric"
    gnd = ground_net(c) if pour else None
    net_currents = power_classes(c, net_currents, gnd)
    widths = {n: max(W, POWER_MIN_W if n != gnd else 0.0, math.ceil(ipc2221_width_mm(i, rise_c, oz) * 20) / 20) for n, i in net_currents.items() if n in c.nets}
    lib = {p["ref"]: load_footprint(fps[p["ref"]]) for p in parts}
    t0, best = time.monotonic(), None
    for gap in [g for g in GAPS if g >= min_gap] or [GAPS[-1]]:
        for bpen in (1.3, 3.0):
            pcb, info = _attempt(c, parts, fps, lib, gap, title, widths, net_currents, gnd, bpen, rise_c, oz)
            if best is None or len(info["failed_nets"]) < len(best[1]["failed_nets"]):
                best = (pcb, info)
            if not info["failed_nets"] or time.monotonic() - t0 > TIME_BUDGET_S:
                break
            if not any(n != gnd for n in info["failed_nets"]) and bpen == 1.3:
                continue            # only the pour failed: a higher B.Cu cost keeps the pour whole
            break
        if not best[1]["failed_nets"] or time.monotonic() - t0 > TIME_BUDGET_S:
            break
    pcb, info = best
    out.write_text(pcb)
    if info["pour"]:
        fill_zones(out)
    return info


def layout_board(c: Circuit, out: Path, tht: bool = False, title: str = "oresme", net_currents: dict | None = None, rise_c: float = 10.0, oz: float = 1.0,
                 gaps=(0.0, 2.5, 4.0, 6.0), first_rots=(0,)) -> dict:
    """Default layout entry: build_pcb with silk refs, net classes and cluster placement, retried with more spacing until DRC is clean and
    the switching hot loop is <= 8 mm; keeps the best by (DRC+unrouted, hot-loop excess, area). Returns build_pcb's info plus "drc", "hotloop_mm"."""
    from oresme.tools.pcbaudit import hotloop, load, HOTLOOP_MAX_MM
    if len(first_rots) > 1:      # try each regulator rotation (cluster re-seated around it); keep the best by (DRC, hot-loop excess, hot loop, area)
        import tempfile
        cand = []
        for fr in first_rots:
            Placer.FIRST_ROT = fr
            try:
                tmp = Path(tempfile.mkdtemp()) / "t.kicad_pcb"
                info = layout_board(c, tmp, tht, title, net_currents, rise_c, oz, gaps)
                cand.append(((info["drc"] + len(info["failed_nets"]), max(0.0, info["hotloop_mm"] - 8.0), info["size_mm"][0] * info["size_mm"][1], info["hotloop_mm"]), tmp, info, fr))
            finally:
                Placer.FIRST_ROT = 0
        _, tmp, info, _fr = min(cand, key=lambda t: t[0])
        out.write_text(tmp.read_text())
        return info
    best = None
    for lam, hw, lf in ((2.0, 20.0, "cLD"), (2.0, 20.0, "cDL"), (1.0, 60.0, "cLD"), (1.0, 60.0, "cDL"), (2.0, 20.0, "LcD"), (1.0, 60.0, "LDc"), (3.0, 60.0, "DcL"), (0.5, 120.0, "cLD")):     # placer weightings: compactness vs hot-loop pull
        Placer.LAM, Placer.HOTW, Placer.ORDER = lam, hw, lf
        for mg in gaps:
            info = build_pcb(c, out, tht, title, net_currents, rise_c=rise_c, oz=oz, min_gap=mg, silk_refs=True)
            bad = sum(m.value for m in layout_measurements(out))
            hl = hotloop(load(out))[0]
            key = (bad + len(info["failed_nets"]), max(0.0, hl - HOTLOOP_MAX_MM), info["size_mm"][0] * info["size_mm"][1])
            if best is None or key < best[0]:
                best = (key, info, out.read_text(), bad, hl)
            if key[0] == 0:
                break          # DRC-clean at this spacing: more spacing only worsens the hot loop
        if best[0][0] == 0 and best[0][1] == 0:
            break
    Placer.LAM, Placer.HOTW, Placer.ORDER = 2.0, 20.0, "cLD"
    _, info, text, bad, hl = best
    out.write_text(text)
    return {**info, "drc": bad, "hotloop_mm": hl}


def fill_zones(pcb: Path, timeout: int = 120) -> bool:
    """Bake the zone fills into the .kicad_pcb (KiCad refills and saves it); fills are then present for DRC/Gerber/STEP."""
    try:
        subprocess.run([KICAD_CLI, "pcb", "drc", "--refill-zones", "--save-board", "-o", str(pcb) + ".drc.rpt", str(pcb)],
                       capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    Path(str(pcb) + ".drc.rpt").unlink(missing_ok=True)
    return True


def _route_all(r: Router, groups, widths, gnd, nets_hi):
    span = lambda g: (max(p.x for p in g) - min(p.x for p in g)) + (max(p.y for p in g) - min(p.y for p in g))
    names = sorted((n for n in groups if n != gnd), key=lambda n: (n not in nets_hi, span(groups[n]), n))
    best = None
    for _ in range(6):      # rip-up and retry: restart with the net that failed moved to the front
        r.setup()
        result, failed, anchors = {}, [], []
        if gnd:
            gid = r.ids[gnd]
            seen_xy = set()
            for p in groups[gnd]:
                if (round(p.x, 3), round(p.y, 3)) in seen_xy:
                    continue          # coincident pads of one footprint (USB-C A1/B12) share one stub+via
                seen_xy.add((round(p.x, 3), round(p.y, 3)))
                if p.tht:
                    anchors.append(r.cell(p.x, p.y))
                    continue
                res = r.route_to_via(gnd, p)
                if res is None:
                    failed.append(gnd)
                    break
                result.setdefault(gnd, []).extend(res)
                anchors.append(r.cell(*next(i[1] for i in res if i[0] == "via")))
        for nm in names:
            res = r.route_net(nm, groups[nm], widths.get(nm, W))
            w0 = widths.get(nm, W)
            for frac in (0.75, 0.55, 0.4, 0.3):     # circ1: a wide power net that cannot be routed is retried narrower and REPORTED narrower (E-PCB-3 then flags it) rather than left unrouted
                if res is not None or w0 <= W * 1.5:
                    break
                w1 = max(W, round(w0 * frac / 0.05) * 0.05)
                res = r.route_net(nm, groups[nm], w1)
                if res is not None:
                    widths[nm] = w1
            if res is None:
                failed.append(nm)
            else:
                result[nm] = res
        if gnd and gnd not in failed and len(anchors) > 1 and not r.anchors_connected(anchors, r.ids[gnd]):
            failed.append(gnd)       # a signal track cut the pour into islands
        if best is None or len(failed) < len(best[1]):
            best = (result, failed)
        sig = [f for f in failed if f != gnd]
        if not failed or not sig or gnd in failed and len(failed) == 1:
            break
        names = [sig[0]] + [x for x in names if x != sig[0]]
    return best


def _label_offsets(rects: dict, box: tuple, size: float = 0.8) -> dict:
    """Reference-text seats (board-frame centre offsets from each part's origin given as rects[ref] = (x0, y0, x1, y1, ox, oy)): above the courtyard
    when free, else below, right, left; never over another part's courtyard or another label, and inside the board outline."""
    taken, out = [], {}
    for ref in sorted(rects, key=lambda r: (r[0] != "U", r)):
        x0, y0, x1, y1, ox, oy = rects[ref]
        w, h = 0.7 * len(ref) + 0.3, size + 0.3
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        seats = [(cx, y0 - 0.85), (cx, y1 + 0.85), (x1 + 0.35 + w / 2, cy), (x0 - 0.35 - w / 2, cy)]
        pick = None
        for sx_, sy_ in seats:
            lb = (sx_ - w / 2, sy_ - h / 2, sx_ + w / 2, sy_ + h / 2)
            ok = lb[0] >= box[0] and lb[1] >= box[1] and lb[2] <= box[2] and lb[3] <= box[3]
            ok = ok and not any(lb[0] < r[2] and r[0] < lb[2] and lb[1] < r[3] and r[1] < lb[3] for q, r in rects.items() if q != ref)
            ok = ok and not any(lb[0] < t[2] and t[0] < lb[2] and lb[1] < t[3] and t[1] < lb[3] for t in taken)
            if ok:
                pick = (sx_, sy_, lb)
                break
        if pick is None:
            pick = (seats[0][0], seats[0][1], (0, 0, 0, 0))
        taken.append(pick[2])
        out[ref] = (pick[0] - ox, pick[1] - oy)
    return out


def _attempt(c, parts, fps, lib, gap, title, widths, net_currents, gnd, bpen, rise_c=10.0, oz=1.0):
    refs = [p["ref"] for p in parts]
    nets_of_pin = c.pin_net
    padnet, nets = {}, set()
    for p in parts:
        ref = p["ref"]
        pm = {**PADMAP.get(p["lib"], {}), **(catalogue.PARTS.get(p["lib"]) or {}).get("padmap", {})}
        padnet[ref] = {}
        for pin in p["_pins"]:
            net = nets_of_pin.get(f"{ref}.{pin}")
            if net:
                padnet[ref][pm.get(pin, pin)] = net
                nets.add(net)
    for p in parts:      # footprint pads with no schematic pin of their own that are electrically the same as another pad (USB-C A4/B9, A1/B12 ...)
        for extra, src in EXTRA_PADS.get(p["lib"], {}).items():
            if src in padnet[p["ref"]]:
                padnet[p["ref"]][extra] = padnet[p["ref"]][src]
    pl = Placer(c, parts, fps, lib, padnet, gap, net_currents, gnd)
    pos = pl.run()
    rects = [pl.rect(r, *pos[r][:2], pos[r][2]) for r in refs]
    margin, ox, oy = 2.0, 25.0, 25.0
    minx, miny = min(r[0] for r in rects), min(r[1] for r in rects)
    sx, sy = round((ox + margin - minx) / 0.25) * 0.25, round((oy + margin - miny) / 0.25) * 0.25
    W_ = math.ceil((max(r[2] for r in rects) + sx - ox + margin) * 4) / 4
    H_ = math.ceil((max(r[3] for r in rects) + sy - oy + margin) * 4) / 4
    body, pads, placement = [], [], {}
    labs = _label_offsets({r: (*[v + o for v, o in zip(rc, (sx, sy, sx, sy))], pos[r][0] + sx, pos[r][1] + sy) for r, rc in zip(refs, rects)},
                          (ox, oy, ox + W_, oy + H_))
    for p in parts:
        ref = p["ref"]
        x, y, k = pos[ref][0] + sx, pos[ref][1] + sy, pos[ref][2]
        placement[ref] = (x, y, k)
        body.append(_place_text(lib[ref][0], fps[ref], ref, p.get("value", ""), x, y, padnet[ref], k, labs.get(ref)))
        for num, dx, dy, hw, hh, th in pl.geo[(ref, k)][0]:
            pads.append(Pad(ref, num, x + dx, y + dy, hw, hh, th, padnet[ref].get(num)))
    box = (ox, oy, ox + W_, oy + H_)
    r = Router(box, pads, bpen)
    widths = dict(widths)          # _route_all may narrow a net that cannot be routed at its IPC-2221 width; the achieved width is what is reported
    groups = {nm: [p for p in pads if p.net == nm] for nm in sorted(nets)}
    groups = {nm: g for nm, g in groups.items() if len(g) > 1}
    necks = {n: max(W, math.ceil(ipc2221_width_mm(i, rise_c, oz) * 20) / 20) for n, i in (net_currents or {}).items() if widths.get(n, W) > W}      # a neck never drops below the IPC-2221 width
    r.neckw = necks
    result, failed = _route_all(r, groups, widths, gnd, set(widths))
    npads = {}
    for q in pads:
        npads.setdefault(q.net, []).append(q)
    near_pad = lambda nm, xa, ya, xb, yb: any(max(abs(q.x - x_), abs(q.y - y_)) < NECK + 0.3 for q in npads.get(nm, ()) for x_, y_ in ((xa, ya), (xb, yb)))      # wide copper never runs within the neck zone of a pad
    tracks, tlen, nvia = [], [], 0
    for nm, items in result.items():
        for it in items:
            if it[0] == "seg":
                (xa, ya), (xb, yb) = it[2], it[3]
                tlen.append((nm, it[1], math.hypot(xb - xa, yb - ya)))
                tracks.append(f'(segment (start {xa:.4f} {ya:.4f}) (end {xb:.4f} {yb:.4f}) (width {widths.get(nm, W) if (len(it) > 4 and it[4] and not near_pad(nm, xa, ya, xb, yb)) else necks.get(nm, W)}) (layer "{"F.Cu" if it[1] == 0 else "B.Cu"}") (net "{nm}") (uuid "{_id()}"))')
            else:
                nvia += 1
                tracks.append(f'(via (at {it[1][0]:.4f} {it[1][1]:.4f}) (size {VIA}) (drill {DRILL}) (layers "F.Cu" "B.Cu") (net "{nm}") (uuid "{_id()}"))')
    if gnd:
        x0, y0, x1, y1 = box
        tracks.append(f'(zone (net "{gnd}") (layer "B.Cu") (uuid "{_id()}") (hatch edge 0.5) (connect_pads (clearance {CLR})) (min_thickness 0.25) '
                      f'(filled_areas_thickness no) (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.4)) '
                      f'(polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))))')
    edge = (f'(gr_rect (start {box[0]} {box[1]}) (end {box[2]} {box[3]}) (stroke (width 0.05) (type default)) (fill no) '
            f'(layer "Edge.Cuts") (uuid "{_id()}"))')
    layers = ('(0 "F.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user) (15 "B.Paste" user) (5 "F.SilkS" user "F.Silkscreen") '
              '(7 "B.SilkS" user "B.Silkscreen") (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user "F.Courtyard") '
              '(29 "B.CrtYd" user "B.Courtyard") (35 "F.Fab" user) (33 "B.Fab" user)')
    pcb = (f'(kicad_pcb (version 20260206) (generator "oresme") (generator_version "10.0") (general (thickness 1.6) (legacy_teardrops no)) '
           f'(paper "A4") (layers {layers}) (setup (pad_to_mask_clearance 0)) \n' + "\n".join(body) + "\n" + "\n".join(tracks) + "\n" + edge + "\n)\n")
    return pcb, {"footprints": {p["ref"]: fps[p["ref"]] for p in parts}, "routed": not failed, "failed_nets": failed, "size_mm": (W_, H_),
                  "widths": {nm: widths.get(nm, W) for nm in groups}, "pads": [(q.ref, q.num, q.x, q.y, q.net) for q in pads], "box": box,
                  "placement": placement, "tracks": tlen, "vias": nvia, "pour": gnd, "gap_mm": gap}


def layout_measurements(pcb: Path) -> list[Measurement]:
    """KiCad DRC (default rules) on the board: drc_violations (errors+warnings) and unconnected_items, class 'calculated'."""
    m = {x.metric: x.value for x in run_drc(pcb)}
    src = "kicad-cli pcb drc (KiCad default rules)"
    return [Measurement("drc_violations", m["drc_errors"] + m["drc_warnings"], Evidence.CALCULATED, src),
            Measurement("unconnected_items", m["drc_unconnected"], Evidence.CALCULATED, src)]


def export_manufacturing(pcb: Path, out: Path, timeout: int = 180) -> dict:
    """Gerbers + drill + 3-D STEP via kicad-cli. {name: name | {"error": msg}} - only files that exist count as success."""
    def run(args, expect: Path, pat: str = "*"):
        try:
            r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            msg = (r.stderr or r.stdout)[-200:].strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"error": str(e)}
        found = [f for f in (expect.glob(pat) if expect.is_dir() else [expect]) if f.exists() and f.stat().st_size > 0]
        return expect.name if r.returncode == 0 and found else {"error": msg or "no output"}
    gd = out / "gerbers"; gd.mkdir(parents=True, exist_ok=True)
    layers = "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts"
    res = {"gerbers": run(["pcb", "export", "gerbers", "--layers", layers, "-o", str(gd) + "/", str(pcb)], gd, "*.gtl")}
    res["drill"] = run(["pcb", "export", "drill", "-o", str(gd) + "/", str(pcb)], gd, "*.drl")
    if isinstance(res["drill"], str):
        res["drill"] = "gerbers/*.drl"
    res["board.step"] = run(["pcb", "export", "step", "--force", "-o", str(out / "board.step"), str(pcb)], out / "board.step")
    return res


def layout_checks(c: Circuit, info: dict, net_currents: dict | None = None, rise_c: float = 10.0, oz: float = 1.0) -> list[Measurement]:
    """Board rules and quality figures from the placed/routed result: IPC-2221 trace width vs known net currents (gate), decoupling-cap
    distance and connector-to-edge distance (advice), plus board_area_mm2 / track_length_mm / via_count / longest_net_mm / decap_max_mm.
    All CALCULATED from the board geometry."""
    out = []
    pour = info.get("pour")
    short = [n for n, i in (net_currents or {}).items() if n in c.nets and n != pour and info["widths"].get(n, 0) + 1e-9 < ipc2221_width_mm(i, rise_c, oz)]
    unrouted = [n for n in (net_currents or {}) if n in info["failed_nets"]]
    out.append(Measurement("trace_width_short_count", float(len(short) + len(unrouted)), Evidence.CALCULATED,
                           f"IPC-2221 ({rise_c:g} C rise, {oz:g} oz, external) width not met on {short + unrouted}"))
    pads = info["pads"]
    far, dists = [], []
    for p in c.parts:
        info_p = catalogue.PARTS.get(p["lib"]) or {}
        if not info_p.get("ic") or info_p.get("kind") in ("mcu", "opamp"):
            continue
        sp = supply_pad(p)
        if sp is None:
            continue
        pad = next((q for q in pads if q[0] == p["ref"] and q[1] == sp), None)
        if pad is None or pad[4] is None:
            continue
        caps = [q for q in pads if q[4] == pad[4] and next(x for x in c.parts if x["ref"] == q[0])["lib"] in ("Device:C", "Device:C_Polarized")]
        d = min((math.hypot(q[2] - pad[2], q[3] - pad[3]) for q in caps), default=1e9)
        dists.append(d)
        if d > 6.0:
            far.append(p["ref"])
    out.append(Measurement("decap_far_count", float(len(far)), Evidence.CALCULATED, f"IC supply pins with no capacitor within 6 mm: {far}"))
    if dists and max(dists) < 1e8:
        out.append(Measurement("decap_max_mm", round(max(dists), 2), Evidence.CALCULATED, "max over IC supply pins of the distance to the nearest capacitor on that net"))
    x0, y0, x1, y1 = info["box"]
    conn = [min(min(q[2] - x0, x1 - q[2], q[3] - y0, y1 - q[3]) for q in pads if q[0] == p["ref"])
            for p in c.parts if catalogue.part_kind(p) in ("conn", "mcu")]
    if conn:
        out.append(Measurement("connector_edge_mm", float(max(conn)), Evidence.CALCULATED, "max over connectors of pad-to-board-edge distance"))
    per_net: dict = {}
    for nm, _l, ln in info.get("tracks", []):
        per_net[nm] = per_net.get(nm, 0.0) + ln
    src = "KiCad board geometry written by build_pcb"
    out.append(Measurement("board_area_mm2", round(info["size_mm"][0] * info["size_mm"][1], 1), Evidence.CALCULATED, src))
    out.append(Measurement("track_length_mm", round(sum(per_net.values()), 1), Evidence.CALCULATED, src + " (pour not counted)"))
    out.append(Measurement("via_count", float(info.get("vias", 0)), Evidence.CALCULATED, src))
    sig = {n: v for n, v in per_net.items() if n != pour}
    out.append(Measurement("longest_net_mm", round(max(sig.values(), default=0.0), 1), Evidence.CALCULATED, src + " (routed copper per net, pour excluded)"))
    return out
