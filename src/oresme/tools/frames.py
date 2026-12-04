"""Structural frames: profile library, 3-D beam-element solver (6 dof/node, Euler-Bernoulli or Timoshenko, consistent mass),
cut list, and solid CAD (build123d) generated from the SAME frame description.

Units: mm, N, MPa, tonne (N*s^2/mm), Hz. Local member axes: x along the member (node a -> b), z the cross-section axis closest to global +Z
(rotated by `roll` deg about x), y = z cross x. Iy bends in the x-z plane (vertical deflection of a horizontal member), Iz in x-y.

Frame description (agent-owned: geometry, profiles, joints only; loads/supports/limits belong to the spec's FrameCase):
  {"nodes": {"A": [x,y,z], ...},
   "members": [{"id","a","b","profile","roll"?,"material"?,"ends"?: [ta, tb]}],      # profile: library name or a dict {A,Iy,Iz,J,w,h,...}
   "joints": {"A": "rigid"|"pinned"|"bracket" | {"type","k_rot"}},  "joint_default": "rigid", "style": "butt"|"mitre", "shear": false}
Joint "bracket" = corner bracket / gusset: the through member at the node (vertical first, then largest section) is continuous, every other
member connects through a rotational spring k_rot [N*mm/rad] (library value ASSUMED, bending about both section axes; torsion rigid).
T-slot extrusion members that are not the through member are ALWAYS bracket-jointed (a "rigid" request is treated as "bracket"); only steel sections can be rigid (welded).
Section properties of extrusions are 'typical manufacturer catalogue (assumed)'; tube/angle/flat are computed from nominal sharp-corner geometry;
IPE/HEA are nominal EN 10365 catalogue values (verify)."""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass, field

import numpy as np
from scipy import linalg as sla

G_MM_S2 = 9810.0
ASSUMED = "typical manufacturer catalogue (assumed)"
SHEAR_K = 0.83          # Timoshenko shear coefficient (assumed, thin-walled sections)
NST = 9                 # stations per member for forces / deflections


class FrameError(ValueError):
    pass


# ------------------------------------------------------------------ profiles
@dataclass(frozen=True)
class Profile:
    name: str
    kind: str                 # extrusion | tube | round | angle | flat | ibeam | custom
    A: float                  # mm2
    Iy: float                 # mm4 (bending in the x-z plane; h along z)
    Iz: float                 # mm4
    J: float                  # mm4
    w: float                  # outer extent along local y, mm
    h: float                  # outer extent along local z, mm
    cy: float = 0.0           # max fibre distance from the centroid along y / z
    cz: float = 0.0
    Imin: float = 0.0         # least principal second moment (buckling)
    family: str = "steel"     # steel | aluminium
    source: str = ""
    bracket_k: float = 0.0    # N*mm/rad of a corner bracket for this series (ASSUMED), 0 = n/a
    series: int = 0           # extrusion grid pitch, mm
    spec: tuple = ()          # geometry parameters for the solid builder

    def mass_per_m(self, rho_g_cm3: float) -> float:
        return self.A * rho_g_cm3 * 1e-3

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("name", "kind", "A", "Iy", "Iz", "J", "w", "h", "Imin", "source")}


# series: (size_y, size_z, A, Iy, Iz, J, slot opening, lip, cavity width, bore d, bracket_k [N*mm/rad], extra centre void (w,h))
_EXTR = {"2020": (20, 20, 190.0, 6.7e3, 6.7e3, 1.1e4, 6.2, 1.8, 11.0, 4.2, 2.0e5, None),
         "2040": (20, 40, 400.0, 3.0e4, 7.4e3, 1.6e4, 6.2, 1.8, 11.0, 4.2, 2.0e5, (6.0, 13.0)),
         "3030": (30, 30, 390.0, 3.7e4, 3.7e4, 5.0e4, 8.2, 2.0, 17.0, 6.8, 6.0e5, None),
         "4040": (40, 40, 640.0, 1.15e5, 1.15e5, 1.6e5, 10.2, 2.5, 24.0, 8.5, 1.5e6, None)}
# EN 10365 / ArcelorMittal nominal: (h, b, A mm2, Iy mm4, Iz mm4, It mm4)
_IBEAM = {"IPE100": (100, 55, 1030, 1.71e6, 1.59e5, 1.20e4), "IPE140": (140, 73, 1640, 5.41e6, 4.49e5, 2.45e4),
          "IPE200": (200, 100, 2850, 1.943e7, 1.42e6, 6.98e4), "HEA100": (96, 100, 2120, 3.49e6, 1.34e6, 5.24e4),
          "HEA140": (133, 140, 3140, 1.033e7, 3.89e6, 8.13e4), "HEA200": (190, 200, 5380, 3.692e7, 1.336e7, 2.10e5)}


def _rects_props(rects):
    """rects [(y0, z0, w, h)] -> centroid, A, Iy, Iz, Iyz about the centroid."""
    A = sum(w * h for _, _, w, h in rects)
    cy = sum(w * h * (y + w / 2) for y, _, w, h in rects) / A
    cz = sum(w * h * (z + h / 2) for _, z, w, h in rects) / A
    Iy = sum(w * h**3 / 12 + w * h * (z + h / 2 - cz) ** 2 for _, z, w, h in rects)
    Iz = sum(h * w**3 / 12 + w * h * (y + w / 2 - cy) ** 2 for y, _, w, h in rects)
    Iyz = sum(w * h * (y + w / 2 - cy) * (z + h / 2 - cz) for y, z, w, h in rects)
    return cy, cz, A, Iy, Iz, Iyz


def get_profile(p) -> Profile:
    """Library name (e.g. '2020', 'SHS40x3', 'RHS60x40x3', 'CHS48.3x3.2', 'L50x50x5', 'FB40x5', 'IPE140') or a dict of section properties."""
    if isinstance(p, dict):
        d = dict(p)
        w, h = float(d.get("w", 20)), float(d.get("h", 20))
        I = min(float(d["Iy"]), float(d["Iz"]))
        return Profile(d.get("name", "custom"), "custom", float(d["A"]), float(d["Iy"]), float(d["Iz"]), float(d["J"]), w, h,
                       float(d.get("cy", w / 2)), float(d.get("cz", h / 2)), float(d.get("Imin", I)), d.get("family", "steel"), d.get("source", "user-supplied"))
    n = str(p).strip().upper().replace(" ", "").replace("HFS5-", "").replace("V-SLOT", "").replace("T-SLOT", "")
    if n in _EXTR:
        sy, sz, A, Iy, Iz, J, *_r = _EXTR[n]
        return Profile(n, "extrusion", A, Iy, Iz, J, sy, sz, sy / 2, sz / 2, min(Iy, Iz), "aluminium", ASSUMED, _EXTR[n][10], int(n[:2]))
    if n in _IBEAM:
        h, b, A, Iy, Iz, It = _IBEAM[n]
        return Profile(n, "ibeam", A, Iy, Iz, It, b, h, b / 2, h / 2, Iz, "steel", "EN 10365 / ArcelorMittal nominal catalogue (verify)")
    m = re.fullmatch(r"(SHS|RHS)([\d.]+)(?:X([\d.]+))?X([\d.]+)", n)
    if m:
        H = float(m.group(2)); W = float(m.group(3) or m.group(2)); t = float(m.group(4))
        if m.group(1) == "SHS" and m.group(3):
            raise FrameError(f"{p}: SHS takes SHS<b>x<t>; use RHS<h>x<w>x<t>")
        if 2 * t >= min(H, W):
            raise FrameError(f"{p}: wall too thick")
        A = H * W - (H - 2 * t) * (W - 2 * t)
        Iy = (W * H**3 - (W - 2 * t) * (H - 2 * t) ** 3) / 12
        Iz = (H * W**3 - (H - 2 * t) * (W - 2 * t) ** 3) / 12
        Am, s = (W - t) * (H - t), 2 * ((W - t) + (H - t))
        return Profile(n, "tube", A, Iy, Iz, 4 * Am * Am * t / s, W, H, W / 2, H / 2, min(Iy, Iz), "steel", "computed from nominal sharp-corner geometry", spec=(W, H, t))
    m = re.fullmatch(r"CHS([\d.]+)X([\d.]+)", n)
    if m:
        D, t = float(m.group(1)), float(m.group(2))
        di = D - 2 * t
        I = math.pi / 64 * (D**4 - di**4)
        return Profile(n, "round", math.pi / 4 * (D * D - di * di), I, I, 2 * I, D, D, D / 2, D / 2, I, "steel", "computed from nominal geometry", spec=(D, t))
    m = re.fullmatch(r"L([\d.]+)X([\d.]+)X([\d.]+)", n)
    if m:
        a, b, t = (float(x) for x in m.groups())      # a = horizontal leg (along y), b = vertical leg (along z)
        rects = [(0, 0, a, t), (0, t, t, b - t)]
        cy, cz, A, Iy, Iz, Iyz = _rects_props(rects)
        Imin = (Iy + Iz) / 2 - math.hypot((Iy - Iz) / 2, Iyz)
        J = (a * t**3 + (b - t) * t**3) / 3
        return Profile(n, "angle", A, Iy, Iz, J, a, b, max(cy, a - cy), max(cz, b - cz), Imin, "steel", "computed from nominal sharp-corner geometry (axes through centroid; stress uses Iy, Iz)", spec=(a, b, t, cy, cz))
    m = re.fullmatch(r"FB([\d.]+)X([\d.]+)", n)
    if m:
        b, t = float(m.group(1)), float(m.group(2))
        return Profile(n, "flat", b * t, b * t**3 / 12, t * b**3 / 12, b * t**3 / 3 * (1 - 0.63 * t / b), b, t, b / 2, t / 2, b * t**3 / 12, "steel", "computed from nominal geometry", spec=(b, t))
    raise FrameError(f"unknown profile {p!r}; library: {list_profiles()} plus SHS<b>x<t>, RHS<h>x<w>x<t>, CHS<d>x<t>, L<a>x<b>x<t>, FB<b>x<t>")


def list_profiles() -> list[str]:
    return [*_EXTR, *_IBEAM]


def default_material(p: Profile) -> str:
    return "Al6063-T5" if p.family == "aluminium" else "Steel-S235"


# ------------------------------------------------------------------ frame model
def _unit(v):
    n = float(np.linalg.norm(v))
    if n < 1e-12:
        raise FrameError("zero-length member")
    return np.asarray(v, float) / n


def member_axes(pa, pb, roll_deg=0.0):
    ex = _unit(np.asarray(pb, float) - np.asarray(pa, float))
    ref = np.array([1.0, 0, 0]) if abs(ex[2]) > 0.99 else np.array([0.0, 0, 1])
    ez = ref - ref.dot(ex) * ex
    ez /= np.linalg.norm(ez)
    ey = np.cross(ez, ex)
    c, s = math.cos(math.radians(roll_deg)), math.sin(math.radians(roll_deg))
    ey, ez = c * ey + s * ez, -s * ey + c * ez
    return ex, ey, ez


_JOINTS = ("rigid", "pinned", "bracket")


class Frame:
    """Validated frame + derived geometry (member axes, through-member / trimming data)."""

    def __init__(self, d: dict):
        if not isinstance(d, dict):
            raise FrameError("frame must be an object")
        bad = [k for k in ("loads", "supports", "cases", "load_cases", "limits") if k in d]
        if bad:
            raise FrameError(f"{bad} are owned by the spec (FrameCase) and cannot be part of the frame description")
        self.d = d
        nodes = d.get("nodes") or {}
        if isinstance(nodes, list):
            nodes = {str(n[0]): n[1:4] for n in nodes}
        if not nodes or len(nodes) > 2000:
            raise FrameError("need 1..2000 nodes")
        self.names = list(nodes)
        self.idx = {n: i for i, n in enumerate(self.names)}
        self.xyz = np.array([[float(c) for c in nodes[n]] for n in self.names], float)
        if self.xyz.shape[1] != 3:
            raise FrameError("nodes are [x,y,z]")
        ms = d.get("members") or []
        if not ms or len(ms) > 4000:
            raise FrameError("need 1..4000 members")
        self.members, seen = [], set()
        for i, m in enumerate(ms):
            mid = str(m.get("id", f"M{i + 1}"))
            if mid in seen:
                raise FrameError(f"duplicate member id {mid}")
            seen.add(mid)
            for e in ("a", "b"):
                if str(m.get(e)) not in self.idx:
                    raise FrameError(f"member {mid}: unknown node {m.get(e)!r}")
            a, b = self.idx[str(m["a"])], self.idx[str(m["b"])]
            prof = get_profile(m.get("profile", "2020"))
            ex, ey, ez = member_axes(self.xyz[a], self.xyz[b], float(m.get("roll", 0)))
            L = float(np.linalg.norm(self.xyz[b] - self.xyz[a]))
            if L < 1.0:
                raise FrameError(f"member {mid} shorter than 1 mm")
            self.members.append(dict(id=mid, a=a, b=b, prof=prof, L=L, ex=ex, ey=ey, ez=ez, mat=m.get("material"), ends=m.get("ends"), i=i))
        self.style = d.get("style", "butt")
        if self.style not in ("butt", "mitre"):
            raise FrameError("style: butt | mitre")
        self.joint_default = d.get("joint_default", "rigid")
        for n, j in (d.get("joints") or {}).items():
            if n not in self.idx:
                raise FrameError(f"joint at unknown node {n!r}")
        self.at = [[] for _ in self.names]            # members touching each node
        for k, m in enumerate(self.members):
            self.at[m["a"]].append(k)
            self.at[m["b"]].append(k)
        self._through = {}

    # -- joints
    def through(self, node: int) -> int | None:
        """Index of the continuous (through) member at a node: most vertical, then largest section, then input order."""
        if node not in self._through:
            ks = self.at[node]
            self._through[node] = min(ks, key=lambda k: (-round(abs(self.members[k]["ex"][2]), 2), -self.members[k]["prof"].A, k)) if ks else None
        return self._through[node]

    def end_joint(self, k: int, end: str) -> tuple[str, float]:
        """(type, k_rot) of member k at end 'a'|'b'. Node-level joint, overridden by the member's own `ends`."""
        m = self.members[k]
        node = m[end]
        ov = (m["ends"] or [None, None])["ab".index(end)] if m["ends"] else None
        j = ov or (self.d.get("joints") or {}).get(self.names[node], self.joint_default)
        kr = None
        if isinstance(j, dict):
            kr, j = j.get("k_rot"), j.get("type", "rigid")
        if j not in _JOINTS:
            raise FrameError(f"joint type {j!r}; use {_JOINTS}")
        if j == "rigid" and m["prof"].kind == "extrusion" and self.through(node) != k:
            j = "bracket"            # T-slot extrusion cannot be welded: a non-continuous member always connects through brackets (stiffness ASSUMED)
        if j == "bracket":
            if ov is None and self.through(node) == k:
                return "rigid", 0.0
            if kr is None:
                kr = m["prof"].bracket_k
            if not kr:
                raise FrameError(f"member {m['id']}: bracket joints need an extrusion profile (or an explicit k_rot)")
            return "bracket", float(kr)
        return j, 0.0

    # -- trimming (solids and cut list)
    def trims(self) -> list[dict]:
        """Per member {'ta','tb': centreline trim at each end, 'aa','ab': cut angle from square, 'long': long-point length, 'cut': centreline cut length}."""
        out = []
        for k, m in enumerate(self.members):
            t, ang = [0.0, 0.0], [0.0, 0.0]
            for e, end in enumerate("ab"):
                node = m[end]
                d_out = m["ex"] if end == "a" else -m["ex"]
                others = [j for j in self.at[node] if j != k]
                if not others:
                    continue
                if self.style == "mitre" and len(self.at[node]) == 2:
                    o = self.members[others[0]]
                    d_o = o["ex"] if o["a"] == node else -o["ex"]
                    dn = float(np.linalg.norm(d_out - d_o))
                    ang[e] = math.degrees(math.acos(min(1.0, max(0.0, (1 - float(d_out @ d_o)) / dn)))) if dn > 1e-9 else 0.0
                    continue
                th = self.through(node)
                if th == k:
                    continue
                T = self.members[th]
                s = max(0.25, float(np.linalg.norm(np.cross(d_out, T["ex"]))))
                t[e] = (T["prof"].w + T["prof"].h) / 4 / s
            Lc = m["L"] - t[0] - t[1]
            if Lc < 1.0:
                raise FrameError(f"member {m['id']} is too short for its joints (cut length {Lc:.1f} mm)")
            half = (m["prof"].w + m["prof"].h) / 4
            lng = Lc + sum(half * math.tan(math.radians(a)) for a in ang)
            out.append(dict(ta=t[0], tb=t[1], aa=ang[0], ab=ang[1], cut=Lc, long=lng))
        return out


# ------------------------------------------------------------------ element matrices
def _plane(EI, L, phi, s):
    c = EI / (L**3 * (1 + phi))
    K = c * np.array([[12, 6 * L, -12, 6 * L], [6 * L, (4 + phi) * L * L, -6 * L, (2 - phi) * L * L],
                      [-12, -6 * L, 12, -6 * L], [6 * L, (2 - phi) * L * L, -6 * L, (4 + phi) * L * L]])
    S = np.diag([1, s, 1, s])
    return S @ K @ S


def _mplane(rho_AL, L, s):
    M = rho_AL / 420 * np.array([[156, 22 * L, 54, -13 * L], [22 * L, 4 * L * L, 13 * L, -3 * L * L],
                                 [54, 13 * L, 156, -22 * L], [-13 * L, -3 * L * L, -22 * L, 4 * L * L]])
    S = np.diag([1, s, 1, s])
    return S @ M @ S


_IY, _IZ = [2, 4, 8, 10], [1, 5, 7, 11]       # (w, thy, w, thy) and (v, thz, v, thz) slots
_ROT_SLOTS = {"a": (4, 5), "b": (10, 11)}


def element(L, E, G, prof: Profile, rho_t, shear, springs):
    """Local 12x12 stiffness/mass of one member. springs {slot: k_rot} (0 = released) condense the member end rotation `phi` out, so the retained
    rotation dofs are the JOINT rotations. Returns (K_ret, M_ret, T, K_full, Q): member end dofs v = T w + Q f_eq (w retained joint dofs, f_eq equivalent load)."""
    A, Iy, Iz, J = prof.A, prof.Iy, prof.Iz, prof.J
    pz = 12 * E * Iy / (SHEAR_K * G * A * L * L) if shear else 0.0
    py = 12 * E * Iz / (SHEAR_K * G * A * L * L) if shear else 0.0
    K = np.zeros((12, 12))
    ea, gj = E * A / L, G * J / L
    for i, j, v in ((0, 0, ea), (0, 6, -ea), (6, 6, ea), (3, 3, gj), (3, 9, -gj), (9, 9, gj)):
        K[i, j] = K[j, i] = v
    K[np.ix_(_IZ, _IZ)] += _plane(E * Iz, L, py, 1)
    K[np.ix_(_IY, _IY)] += _plane(E * Iy, L, pz, -1)
    M = np.zeros((12, 12))
    rAL = rho_t * A * L
    for i, j, v in ((0, 0, 2), (0, 6, 1), (6, 6, 2), (3, 3, 2 * (Iy + Iz) / A), (3, 9, (Iy + Iz) / A), (9, 9, 2 * (Iy + Iz) / A)):
        M[i, j] = M[j, i] = rAL / 6 * v
    M[np.ix_(_IZ, _IZ)] += _mplane(rAL, L, 1)
    M[np.ix_(_IY, _IY)] += _mplane(rAL, L, -1)
    if not springs:
        return K, M, np.eye(12), K, np.zeros((12, 12))
    S = list(springs)
    n = 12 + len(S)
    P = np.zeros((12, n))                               # member end dofs v = P [w; phi]
    for i in range(12):
        if i not in S:
            P[i, i] = 1.0
    for j, sl in enumerate(S):
        P[sl, 12 + j] = 1.0
    Kb = P.T @ K @ P
    for j, sl in enumerate(S):
        k = springs[sl]
        Kb[sl, sl] += k
        Kb[12 + j, 12 + j] += k
        Kb[sl, 12 + j] -= k
        Kb[12 + j, sl] -= k
    Krr, Kri, Kii = Kb[:12, :12], Kb[:12, 12:], Kb[12:, 12:]
    X = -np.linalg.solve(Kii, Kri.T)                     # phi = X w
    Kc = Krr + Kri @ X
    T = P[:, :12] + P[:, 12:] @ X
    Q = np.zeros((12, 12))
    Q[:, S] = P[:, 12:] @ np.linalg.inv(Kii)        # internal end rotations driven by the member's own load
    return 0.5 * (Kc + Kc.T), T.T @ M @ T, T, K, Q


def _local_eq_load(wl, L):
    """Equivalent nodal load (12) of a uniform local line load wl = (wx, wy, wz) N/mm."""
    wx, wy, wz = wl
    f = np.zeros(12)
    f[0] = f[6] = wx * L / 2
    f[1] = f[7] = wy * L / 2
    f[5], f[11] = wy * L * L / 12, -wy * L * L / 12
    f[2] = f[8] = wz * L / 2
    f[4], f[10] = -wz * L * L / 12, wz * L * L / 12
    return f


# ------------------------------------------------------------------ analysis
def _region_nodes(fr: Frame, reg: dict) -> list[int]:
    if reg.get("all"):
        return list(range(len(fr.names)))
    if "node" in reg:
        return [fr.idx[str(reg["node"])]]
    ax = "xyz".index(reg["axis"])
    side = reg.get("side", "min")
    v = float(reg["value"]) if side == "value" else (fr.xyz[:, ax].min() if side == "min" else fr.xyz[:, ax].max())
    tol = float(reg.get("tol", 1.0))
    return [i for i in range(len(fr.names)) if abs(fr.xyz[i, ax] - v) <= tol]


_FIX = {"pinned": [0, 1, 2], "fixed": [0, 1, 2, 3, 4, 5], "roller": [2]}
_DOF = {"ux": 0, "uy": 1, "uz": 2, "rx": 3, "ry": 4, "rz": 5}


@dataclass
class Result:
    frame: Frame
    u: np.ndarray
    reactions: dict
    members: list
    freqs: list
    equilibrium_error: float
    max_deflection_mm: float
    notes: list = field(default_factory=list)


def analyze(frame, case: dict | None = None, materials: dict | None = None, modes: int = 3) -> Result:
    """Static + modal solve. case: {"supports":[{region|node, "fix": pinned|fixed|roller|[ux..rz]}], "loads":[{region|node, "force":[fx,fy,fz,(mx,my,mz)] | "mass_kg",
    "mode": "line"|"nodes"} | {"member": id, "w": [wx,wy,wz] (global N/mm)}], "self_weight": bool, "k_buckling": 1.0}.
    materials {profile name or member id: material name} overrides the library default (spec-owned)."""
    from oresme.calc.materials import get_material
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    case = case or {}
    N, ndof = len(fr.names), 6 * len(fr.names)
    K, M = np.zeros((ndof, ndof)), np.zeros((ndof, ndof))
    F = np.zeros(ndof)
    shear = bool(fr.d.get("shear", False))
    mem = []
    wsw = bool(case.get("self_weight"))
    member_w = {}                                      # member index -> global line load
    lump = np.zeros(N)                                 # extra translational mass, tonne
    for ld in case.get("loads") or []:
        if "member" in ld:
            k = next((i for i, m in enumerate(fr.members) if m["id"] == str(ld["member"])), None)
            if k is None:
                raise FrameError(f"load on unknown member {ld['member']}")
            member_w[k] = member_w.get(k, np.zeros(3)) + np.asarray(ld["w"], float)
            continue
        nodes = _region_nodes(fr, ld)
        if "mass_kg" in ld:
            force, mass = np.array([0, 0, -float(ld["mass_kg"]) * 9.80665]), float(ld["mass_kg"]) * 1e-3
        else:
            force, mass = np.zeros(3), 0.0
            f = [float(x) for x in ld["force"]]
            force = np.array(f[:3])
            if len(f) == 6:
                for n in nodes:
                    F[6 * n + 3:6 * n + 6] += np.array(f[3:]) / len(nodes)
        ns = set(nodes)
        line = [k for k, m in enumerate(fr.members) if m["a"] in ns and m["b"] in ns] if ld.get("mode", "line") == "line" and "node" not in ld else []
        if line:
            tot = sum(fr.members[k]["L"] for k in line)
            for k in line:
                member_w[k] = member_w.get(k, np.zeros(3)) + force / tot
                for n in (fr.members[k]["a"], fr.members[k]["b"]):
                    lump[n] += mass * fr.members[k]["L"] / tot / 2
        elif nodes:
            for n in nodes:
                F[6 * n:6 * n + 3] += force / len(nodes)
                lump[n] += mass / len(nodes)
        else:
            raise FrameError(f"load region {ld} contains no node")
    for k, m in enumerate(fr.members):
        p = m["prof"]
        mname = (materials or {}).get(m["id"]) or (materials or {}).get(p.name) or m["mat"] or default_material(p)
        mt = get_material(mname)
        E, G = mt.E_mpa, mt.E_mpa / (2 * (1 + mt.nu))
        rho = mt.density_g_cm3 * 1e-9
        sp = {}
        jt = {end: fr.end_joint(k, end) for end in "ab"}
        for end in "ab":
            typ, kr = jt[end]
            if typ != "rigid":
                for sl in _ROT_SLOTS[end]:
                    sp[sl] = kr if typ == "bracket" else 0.0
                if typ == "pinned" and not (end == "b" and jt["a"][0] == "pinned"):
                    sp[3 if end == "a" else 9] = 0.0          # a pin (ball joint) also releases torsion; one release per bar keeps the element stable
        Kr, Mr, T, Kf, Q = element(m["L"], E, G, p, rho, shear, sp)
        R3 = np.vstack([m["ex"], m["ey"], m["ez"]])
        Tg = np.kron(np.eye(4), R3)
        w = member_w.get(k, np.zeros(3)).copy()
        if wsw:
            w[2] -= rho * p.A * G_MM_S2
        wl = R3 @ w
        feq = _local_eq_load(wl, m["L"])
        idx = np.r_[6 * m["a"]:6 * m["a"] + 6, 6 * m["b"]:6 * m["b"] + 6]
        K[np.ix_(idx, idx)] += Tg.T @ Kr @ Tg
        M[np.ix_(idx, idx)] += Tg.T @ Mr @ Tg
        F[idx] += Tg.T @ (T.T @ feq)
        mem.append(dict(m=m, E=E, G=G, mat=mt, T=T, Q=Q, Kf=Kf, Tg=Tg, idx=idx, feq=feq, wl=wl))
    for n in range(N):
        for c in range(3):
            M[6 * n + c, 6 * n + c] += lump[n]
    fixed = np.zeros(ndof, bool)
    for s in case.get("supports") or []:
        fx = s.get("fix", "pinned")
        dofs = _FIX[fx] if isinstance(fx, str) else [_DOF[x] for x in fx]
        for n in _region_nodes(fr, s):
            for c in dofs:
                fixed[6 * n + c] = True
    if not fixed.any():
        raise FrameError("no supports: the spec case fixes nothing (rigid-body motion)")
    dk = np.diag(K)
    active = dk > 1e-9 * dk.max()
    free = active & ~fixed
    tr_dead = [fr.names[i // 6] for i in np.flatnonzero(~active & ~fixed) if i % 6 < 3]
    if tr_dead:               # a translation with no stiffness is a mechanism (a rotation with none is just an unused pin dof)
        raise FrameError(f"frame is unstable: node(s) {sorted(set(tr_dead))[:6]} can translate freely (pinned joints without a bracing path, or an unconnected node)")
    u = np.zeros(ndof)
    try:
        cf = sla.cho_factor(K[np.ix_(free, free)])
        u[free] = sla.cho_solve(cf, F[free])
    except (np.linalg.LinAlgError, sla.LinAlgError) as e:
        raise FrameError("frame is unstable (mechanism or insufficient supports): add members/supports or rigid joints") from e
    ext = max(float(np.ptp(fr.xyz, axis=0).max()), 1.0)
    if not np.all(np.isfinite(u)) or np.abs(u[np.r_[[6 * n + c for n in range(N) for c in range(3)]]]).max() > 100 * ext:
        raise FrameError("frame is unstable (mechanism): displacements are unbounded")
    Rv = K @ u - F
    react = {fr.names[n]: [float(Rv[6 * n + c]) for c in range(6)] for n in range(N) if fixed[6 * n:6 * n + 6].any()}
    # equilibrium: applied nodal loads (incl. equivalent member loads) + reactions must sum to zero (forces and moments about the origin)
    Rfull = np.where(fixed, Rv, 0.0)
    tot = F.reshape(N, 6) + Rfull.reshape(N, 6)
    fres = np.abs(tot[:, :3].sum(0)).max()
    mres = np.abs((tot[:, 3:].sum(0)) + np.cross(fr.xyz, tot[:, :3]).sum(0)).max()
    scale = max(np.abs(F.reshape(N, 6)[:, :3]).sum(), 1e-9)
    eq = float(max(fres, mres / ext) / scale)
    res = Result(fr, u, react, [], [], eq, 0.0)
    _recover(res, mem, fr, case)
    if modes:
        res.freqs = _modal(K, M, free, modes)
    return res


def _modal(K, M, free, k):
    Kf, Mf = K[np.ix_(free, free)], M[np.ix_(free, free)]
    n = Kf.shape[0]
    k = min(k, n - 1)
    if k < 1:
        return []
    try:
        if n <= 600:
            w = sla.eigh(Kf, Mf, eigvals_only=True, subset_by_index=[0, k - 1])
        else:
            from scipy.sparse import csc_matrix
            from scipy.sparse.linalg import eigsh
            w = np.sort(eigsh(csc_matrix(Kf), k=k, M=csc_matrix(Mf), sigma=0, which="LM", return_eigenvectors=False))
    except Exception:
        return []
    return [float(math.sqrt(max(x, 0.0)) / (2 * math.pi)) for x in w]


def _recover(res: Result, mem, fr: Frame, case: dict):
    kb = float(case.get("k_buckling", 1.0))
    chain = _chains(fr)
    dmax = 0.0
    for k, e in enumerate(mem):
        m, p, L = e["m"], e["m"]["prof"], e["m"]["L"]
        uloc = e["Tg"] @ res.u[e["idx"]]
        v = e["T"] @ uloc + e["Q"] @ e["feq"]                                   # member end dofs (incl. phi at released/sprung ends)
        Fl = e["Kf"] @ v - e["feq"]                         # forces applied to the member at its ends (local)
        wx, wy, wz = e["wl"]
        xs = np.linspace(0, L, NST)
        N = -(Fl[0] + wx * xs)
        My = Fl[4] + xs * Fl[2] + wz * xs**2 / 2
        Mz = Fl[5] - xs * Fl[1] - wy * xs**2 / 2
        T = np.full_like(xs, Fl[3])
        sig = np.abs(N) / p.A + np.abs(My) * p.cz / p.Iy + np.abs(Mz) * p.cy / p.Iz
        xi = xs / L
        h1, h2, h3, h4 = 1 - 3 * xi**2 + 2 * xi**3, L * (xi - 2 * xi**2 + xi**3), 3 * xi**2 - 2 * xi**3, L * (-xi**2 + xi**3)
        dv = h1 * v[1] + h2 * v[5] + h3 * v[7] + h4 * v[11] + wy * xs**2 * (L - xs) ** 2 / (24 * e["E"] * p.Iz)
        dw = h1 * v[2] - h2 * v[4] + h3 * v[8] - h4 * v[10] + wz * xs**2 * (L - xs) ** 2 / (24 * e["E"] * p.Iy)
        du = v[0] * (1 - xi) + v[6] * xi
        R3 = np.vstack([m["ex"], m["ey"], m["ez"]])
        pa = np.array([res.u[6 * m["a"] + c] for c in range(3)])
        pb = np.array([res.u[6 * m["b"] + c] for c in range(3)])
        # station displacement = rigid interpolation of end-node translation (global) + local bending relative to the chord
        chord = (1 - xi)[:, None] * pa + xi[:, None] * pb
        lc = R3 @ (pb - pa)
        rel = np.stack([du - ((1 - xi) * (R3 @ pa)[0] + xi * (R3 @ pb)[0]) + 0 * xs,
                        dv - ((1 - xi) * (R3 @ pa)[1] + xi * (R3 @ pb)[1]),
                        dw - ((1 - xi) * (R3 @ pa)[2] + xi * (R3 @ pb)[2])], 1)
        disp = chord + rel @ R3
        dmax = max(dmax, float(np.linalg.norm(disp, axis=1).max()))
        Lbuck = chain[k]
        Imin = p.Imin or min(p.Iy, p.Iz)
        Pe = math.pi**2 * e["E"] * Imin / (kb * Lbuck) ** 2
        sy = e["mat"].yield_mpa
        Pcr = Pe if Pe / p.A <= sy / 2 else p.A * sy * (1 - sy * p.A / (4 * Pe))
        comp = float(max(-N.min(), 0.0))
        res.members.append(dict(id=m["id"], profile=p.name, L=L, N_max_compr=comp, N_max_tens=float(max(N.max(), 0.0)), M_max=float(max(np.abs(My).max(), np.abs(Mz).max())),
                                sigma=float(sig.max()), yield_mpa=sy, sf=sy / max(float(sig.max()), 1e-12), Pcr=Pcr, buckling_factor=(Pcr / comp if comp > 1e-9 else math.inf),
                                L_buck=Lbuck, torsion=float(abs(Fl[3])), end_forces=[float(x) for x in Fl], max_disp=float(np.linalg.norm(disp, axis=1).max()), slender=kb * Lbuck / math.sqrt(Imin / p.A)))
    res.max_deflection_mm = dmax


def _chains(fr: Frame) -> list[float]:
    """Buckling length per member: collinear members of the same profile/roll joined through a node that has only those two members count as ONE column,
    so splitting a column with an intermediate node cannot raise its Euler load."""
    par = list(range(len(fr.members)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for n, ks in enumerate(fr.at):
        if len(ks) == 2:
            a, b = (fr.members[k] for k in ks)
            if abs(abs(float(a["ex"] @ b["ex"])) - 1) < 1e-6 and a["prof"].name == b["prof"].name and abs(abs(float(a["ey"] @ b["ey"])) - 1) < 1e-6:
                par[find(ks[0])] = find(ks[1])
    tot: dict = {}
    for k, m in enumerate(fr.members):
        tot[find(k)] = tot.get(find(k), 0.0) + m["L"]
    return [tot[find(k)] for k in range(len(fr.members))]


# ------------------------------------------------------------------ metrics, summary
def summary(frame, materials: dict | None = None) -> dict:
    from oresme.calc.materials import get_material
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    mass = 0.0
    for m in fr.members:
        p = m["prof"]
        mn = (materials or {}).get(m["id"]) or (materials or {}).get(p.name) or m["mat"] or default_material(p)
        mass += p.A * m["L"] * get_material(mn).density_g_cm3 * 1e-3
    return dict(frame_mass_g=mass, member_count=float(len(fr.members)), frame_total_length_mm=float(sum(m["L"] for m in fr.members)))


def frame_metrics(frame, case: dict, materials: dict | None = None, modes: int = 3) -> tuple[dict, list[str]]:
    """{metric: value} for one spec case (no @ID suffix) + human-readable notes. Raises FrameError when the frame cannot be solved."""
    r = analyze(frame, case, materials, modes)
    if r.equilibrium_error > 1e-6:
        raise FrameError(f"equilibrium residual {r.equilibrium_error:.2e} > 1e-6: solution rejected")
    sig = max(m["sigma"] for m in r.members)
    out = {"frame_max_deflection_mm": r.max_deflection_mm, "frame_max_stress_mpa": sig, "frame_sf": min(min(m["sf"] for m in r.members), 1e3),
           "frame_buckling_factor": min(min(m["buckling_factor"] for m in r.members), 1e3)}
    if r.freqs:
        out["frame_first_mode_hz"] = r.freqs[0]
    wc = max(r.members, key=lambda m: m["sigma"])
    wb = min(r.members, key=lambda m: m["buckling_factor"])
    notes = [f"equilibrium residual {r.equilibrium_error:.1e}", f"highest stress {wc['sigma']:.3g} MPa in {wc['id']} ({wc['profile']}, SF {wc['sf']:.3g})",
             "stress = |N|/A + |My|c/I + |Mz|c/I (conservative sum; shear and torsion stress not included)",
             (f"buckling: weakest {wb['id']} {wb['profile']} Pcr {wb['Pcr']:.0f} N vs {wb['N_max_compr']:.0f} N, KL/r {wb['slender']:.0f}" if wb["N_max_compr"] > 0 else "buckling: no member in compression"),
             "reactions (N): " + ", ".join(f"{k}=({v[0]:.0f},{v[1]:.0f},{v[2]:.0f})" for k, v in list(r.reactions.items())[:8]),
             "modes (Hz): " + ", ".join(f"{f:.1f}" for f in r.freqs)]
    return out, notes


def frame_case_dict(fc) -> dict:
    return dict(supports=fc.supports, loads=fc.loads, self_weight=fc.self_weight, k_buckling=fc.k_buckling)


# ------------------------------------------------------------------ cut list
def cut_list(frame, materials: dict | None = None) -> list[dict]:
    from oresme.calc.materials import get_material
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    tr = fr.trims()
    groups: dict = {}
    for m, t in zip(fr.members, tr):
        p = m["prof"]
        mn = (materials or {}).get(m["id"]) or (materials or {}).get(p.name) or m["mat"] or default_material(p)
        key = (p.name, round(t["long"], 1), round(t["aa"], 1), round(t["ab"], 1), mn)
        g = groups.setdefault(key, dict(profile=p.name, material=mn, length_mm=round(t["long"], 1), angle_a_deg=round(t["aa"], 1), angle_b_deg=round(t["ab"], 1),
                                        qty=0, mass_g_each=p.A * t["cut"] * get_material(mn).density_g_cm3 * 1e-3, members=[]))
        g["qty"] += 1
        g["members"].append(m["id"])
    rows = sorted(groups.values(), key=lambda r: (r["profile"], -r["length_mm"]))
    for r in rows:
        r["total_length_mm"] = round(r["qty"] * r["length_mm"], 1)
        r["total_mass_g"] = round(r["qty"] * r["mass_g_each"], 2)
        r["mass_g_each"] = round(r["mass_g_each"], 2)
    return rows


def write_cut_list(frame, path, materials: dict | None = None) -> str:
    rows = cut_list(frame, materials)
    cols = ["profile", "material", "length_mm", "angle_a_deg", "angle_b_deg", "qty", "mass_g_each", "total_length_mm", "total_mass_g", "members"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] if c != "members" else " ".join(r["members"]) for c in cols])
        for prof in dict.fromkeys(r["profile"] for r in rows):
            rr = [r for r in rows if r["profile"] == prof]
            w.writerow([f"TOTAL {prof}", "", "", "", "", sum(r["qty"] for r in rr), "", round(sum(r["total_length_mm"] for r in rr), 1), round(sum(r["total_mass_g"] for r in rr), 2), ""])
        w.writerow(["TOTAL ALL", "", "", "", "", sum(r["qty"] for r in rows), "", round(sum(r["total_length_mm"] for r in rows), 1), round(sum(r["total_mass_g"] for r in rows), 2), ""])
    return str(path)


def bracket_sites(fr: Frame) -> list[dict]:
    """Corner-bracket positions: one per bracket-jointed end of a T-slot extrusion member that meets its through member at an angle."""
    out = []
    for k, m in enumerate(fr.members):
        p = m["prof"]
        if p.kind != "extrusion":
            continue
        for end in "ab":
            if fr.end_joint(k, end)[0] != "bracket":
                continue
            node = m[end]
            th = fr.members[fr.through(node)]
            d_s = m["ex"] if end == "a" else -m["ex"]
            q = th["ex"] if th["a"] == node else -th["ex"]         # from the node into the through member's body (the inside of the corner)
            q = q - float(q @ d_s) * d_s
            if np.linalg.norm(q) < 0.2:                  # in-line splice: no corner bracket
                continue
            out.append(dict(k=k, end=end, node=node, d_s=d_s, q=_unit(q)))
    return out


def fastener_counts(frame) -> dict:
    """{'corner bracket <series>': n, 'T-nut <series>': 2n, 'screw': 2n} for the bracket joints (1 bracket, 2 T-nuts, 2 screws per slave end)."""
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    out: dict = {}
    for b in bracket_sites(fr):
        n = fr.members[b["k"]]["prof"].name
        for key, c in ((f"corner bracket {n}", 1), (f"T-nut {n}", 2), (f"ISO 4762 {_SCREW.get(n, 'M5')}x10", 2)):
            out[key] = out.get(key, 0) + c
    return out


_SCREW = {"2020": "M5", "3030": "M6", "4040": "M8"}


# ------------------------------------------------------------------ solids (build123d imported lazily: the CAD subprocess owns OCC)
LAST: list = []        # frames turned into solids by the running script (the CAD worker writes frame.json from this)


def _section(p: Profile, L: float):
    """Solid of the cross-section extruded along +Z for L; section x = local y, section y = local z, origin at the centroid."""
    from build123d import Align, Box, Cylinder, Pos, Polygon, extrude
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    if p.kind in ("custom", "flat"):
        return Box(p.w, p.h, L, align=mn)
    if p.kind == "tube":
        W, H, t = p.spec
        return Box(W, H, L, align=mn) - Box(W - 2 * t, H - 2 * t, L, align=mn)
    if p.kind == "round":
        D, t = p.spec
        return Cylinder(D / 2, L, align=mn) - Cylinder(D / 2 - t, L, align=mn)
    if p.kind == "angle":
        a, b, t, cy, cz = p.spec
        mm = (Align.MIN, Align.MIN, Align.MIN)
        return Pos(-cy, -cz, 0) * (Box(a, t, L, align=mm) + Pos(0, t, 0) * Box(t, b - t, L, align=mm))
    if p.kind == "ibeam":
        h, b = p.h, p.w
        tf = {"IPE100": 5.7, "IPE140": 6.9, "IPE200": 8.5, "HEA100": 8.0, "HEA140": 8.5, "HEA200": 10.0}[p.name]
        tw = {"IPE100": 4.1, "IPE140": 4.7, "IPE200": 5.6, "HEA100": 5.0, "HEA140": 5.5, "HEA200": 6.5}[p.name]
        return Pos(0, (h - tf) / 2, 0) * Box(b, tf, L, align=mn) + Pos(0, -(h - tf) / 2, 0) * Box(b, tf, L, align=mn) + Box(tw, h - 2 * tf, L, align=mn)
    # extrusion: square/rect grid of pitch s, T-slot on every outer cell face, bore in every cell
    sy, sz, A, Iy, Iz, J, op, lip, cw, bore, bk, void = _EXTR[p.name]
    s = p.series
    body = Box(sy, sz, L, align=mn)
    cut_area = sy * sz - A
    nslot = (sy // s) * 2 + (sz // s) * 2
    ncell = (sy // s) * (sz // s)
    cut_area -= ncell * math.pi / 4 * bore**2 + (void[0] * void[1] if void else 0)
    cw_b = cw * 0.55
    cd = (cut_area / nslot - op * lip) / ((cw + cw_b) / 2)
    cuts = []
    pts_uv = [(-op / 2, -0.01), (op / 2, -0.01), (op / 2, lip), (cw / 2, lip), (cw_b / 2, lip + cd), (-cw_b / 2, lip + cd), (-cw / 2, lip), (-op / 2, lip)]
    for n, fy, fz in ((sy // s, 0, 1), (sy // s, 0, -1), (sz // s, 1, 0), (sz // s, -1, 0)):     # n slots along each outer face
        H = (sz if fz else sy) / 2
        for i in range(n):
            u = -((n - 1) * s) / 2 + i * s
            pts = [(u + uu, fz * (H - vv)) if fz else (fy * (H - vv), u + uu) for uu, vv in pts_uv]
            if sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) < 0:
                pts = pts[::-1]                                  # counter-clockwise, so the extrusion goes +Z
            cuts.append(extrude(Polygon(*pts, align=None), amount=L))
    for cy_ in range(sy // s):
        for cz_ in range(sz // s):
            cuts.append(Pos(-(sy - s) / 2 + cy_ * s, -(sz - s) / 2 + cz_ * s, 0) * Cylinder(bore / 2, L, align=mn))
    if void:
        cuts.append(Box(void[0], void[1], L, align=mn))
    for c in cuts:
        body = body - c
    return body


def section_area(p: Profile) -> float:
    """Cross-section area of the CAD solid (mm2). Extrusion sections are simplified T-slot shapes whose slot depth is solved to MATCH the catalogue A; IPE/HEA sharp-corner solids are ~2-4 % below the catalogue A (fillets)."""
    return float(_section(p, 1.0).volume)


def _loc(origin, xdir, zdir):
    from build123d import Location, Plane
    return Location(Plane(origin=tuple(float(x) for x in origin), x_dir=tuple(float(x) for x in xdir), z_dir=tuple(float(x) for x in zdir)))


def member_solid(fr: Frame, k: int, tr: dict):
    """Trimmed member as a build123d Solid placed in world coordinates (butt: straight cuts; mitre: bisector planes at 2-member nodes)."""
    from build123d import Box, Pos
    m, p = fr.members[k], fr.members[k]["prof"]
    mit = []
    if fr.style == "mitre":
        for end in "ab":
            node = m[end]
            if len(fr.at[node]) != 2:
                continue
            o = fr.members[[j for j in fr.at[node] if j != k][0]]
            d_out = m["ex"] if end == "a" else -m["ex"]
            d_o = o["ex"] if o["a"] == node else -o["ex"]
            n = d_out - d_o
            if np.linalg.norm(n) > 1e-9:
                mit.append((end, node, n / np.linalg.norm(n)))
    if not mit:
        return _loc(fr.xyz[m["a"]] + m["ex"] * tr["ta"], m["ey"], m["ex"]) * _section(p, tr["cut"])
    ext = max(p.w, p.h) * 1.5
    mt = {e for e, _, _ in mit}
    sa = -ext if "a" in mt else tr["ta"]
    sb = m["L"] + ext if "b" in mt else m["L"] - tr["tb"]
    s = _loc(fr.xyz[m["a"]] + m["ex"] * sa, m["ey"], m["ex"]) * _section(p, sb - sa)
    for _, node, n in mit:
        xd = _unit(np.cross(n, [0, 0, 1]) if abs(n[2]) < 0.99 else np.cross(n, [1, 0, 0]))
        s = s & (_loc(fr.xyz[node], xd, n) * (Pos(0, 0, 10000.0) * Box(20000.0, 20000.0, 20000.0)))
    return s


def frame_solid(frame, hardware: bool = True, name: str = "frame"):
    """Labelled build123d Compound of the frame: one solid per member (label = member id), plus corner brackets / T-nuts / screws for bracket joints.
    Registers an Assembly (so the export writes BOM.csv with cut lengths and fastener counts)."""
    from build123d import Pos
    from oresme.tools import assembly as A
    from oresme.tools import standard_parts as sp
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    LAST.append(fr.d)
    tr = fr.trims()
    asm = A.Assembly(name)
    for k, (m, t) in enumerate(zip(fr.members, tr)):
        s = member_solid(fr, k, t)
        asm.add(m["id"], s, 1, m["mat"] or default_material(m["prof"]), f"{m['prof'].name} x {t['long']:.1f} mm")
    if hardware:
        for cnt, b in enumerate(bracket_sites(fr), 1):
            k, end, node, d_s, q = b["k"], b["end"], b["node"], b["d_s"], b["q"]
            m = fr.members[k]
            p = m["prof"]
            if p.name not in sp._EXTR_HW:
                continue
            hw = sp.lookup("tnut", p.name)
            half_q = abs(float(m["ey"] @ q)) * p.w / 2 + abs(float(m["ez"] @ q)) * p.h / 2
            C = fr.xyz[node] + d_s * tr[k]["ta" if end == "a" else "tb"] + q * half_q
            loc = _loc(C, d_s, q)
            asm.add(f"bracket_{cnt}", loc * sp.corner_bracket(p.name), 1, "steel (assumed)", f"corner bracket {p.name}")
            for leg in (0, 1):
                off = hw["br_leg"] / 2
                if leg == 0:
                    nut = Pos(off, 0, -hw["tnut_h"] - 0.5) * sp.tnut(p.name)
                    scr = Pos(off, 0, hw["br_t"]) * sp.screw(hw["screw"], 10.0)
                else:
                    nut = Pos(-hw["tnut_h"] - 0.5, 0, off) * _rot_y90(sp.tnut(p.name))
                    scr = Pos(hw["br_t"], 0, off) * _rot_y90(sp.screw(hw["screw"], 10.0))
                asm.add(f"tnut_{cnt}_{leg}", loc * nut, 1, "steel (assumed)", f"T-nut {p.name} ({hw['screw']})")
                asm.add(f"screw_{cnt}_{leg}", loc * scr, 1, "steel (assumed)", f"ISO 4762 {hw['screw']}x10")
    return asm.compound()


def _rot_y90(s):
    from build123d import Rot
    return Rot(Y=90) * s


def part_densities(frame, materials: dict | None = None) -> dict:
    """{solid label: g/cm3} for the CAD worker: members by their (spec-overridable) material, hardware as steel."""
    from oresme.calc.materials import get_material
    fr = frame if isinstance(frame, Frame) else Frame(frame)
    out = {}
    for m in fr.members:
        mn = (materials or {}).get(m["id"]) or (materials or {}).get(m["prof"].name) or m["mat"] or default_material(m["prof"])
        out[m["id"]] = get_material(mn).density_g_cm3
    for i in range(1, len(bracket_sites(fr)) + 1):
        out.update({f"bracket_{i}": 7.85, **{f"{h}_{i}_{j}": 7.85 for h in ("tnut", "screw") for j in (0, 1)}})
    return out


def frame_script(frame: dict) -> str:
    """CAD script that builds the frame solids (what `build` runs when a frame is the design)."""
    return "from build123d import *\nfrom oresme.tools.frames import frame_solid\nresult = frame_solid(" + json.dumps(frame, sort_keys=True) + ")\n"
