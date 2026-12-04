"""Structural diff of two circuit descriptions (the set_circuit DSL) + intrinsic connectivity checks (NetlistBench-style per-edit verification).
Pure and deterministic. Output is TOOL OUTPUT / ADVICE only: it never writes the ledger and never passes or fails a requirement."""
from __future__ import annotations

import copy


def _parts(c: dict) -> dict[str, tuple[str, str]]:
    return {p["ref"]: (p.get("lib", ""), str(p.get("value", ""))) for p in c.get("parts", [])}


def _nets(c: dict) -> dict[str, frozenset]:
    return {n: frozenset(p) for n, p in c.get("nets", {}).items() if p}


def _ground(n: str) -> bool:
    return n in ("GND", "0")


def intrinsic_checks(c: dict, pins_of: dict[str, list[str]] | None = None) -> list[str]:
    """Floating nets (single pin, not a power flag), unconnected part pins (not listed in no_connect), nets with no ground path name."""
    out = []
    flags, nc = set(c.get("power_flags", [])), set(c.get("no_connect", []))
    for n, pins in sorted(_nets(c).items()):
        if len(pins) < 2 and n not in flags and not _ground(n):
            out.append(f"FLOATING net {n}: only pin {next(iter(pins))} (nothing else connects to it)")
    if pins_of:
        conn = {p for pins in _nets(c).values() for p in pins}
        miss = [f"{r}.{k}" for r in sorted(pins_of) for k in pins_of[r] if f"{r}.{k}" not in conn and f"{r}.{k}" not in nc]
        if miss:
            out.append(f"UNCONNECTED pins ({len(miss)}, not in no_connect): {', '.join(miss[:12])}" + (" ..." if len(miss) > 12 else ""))
    refs = set(_parts(c))
    stray = sorted({p.split('.')[0] for pins in _nets(c).values() for p in pins} - refs)
    if stray:
        out.append(f"nets reference unknown parts: {stray}")
    isolated = sorted(r for r in refs if not any(p.startswith(r + ".") for pins in _nets(c).values() for p in pins))
    if isolated:
        out.append(f"parts with no connection at all: {isolated}")
    return out


def diff(old: dict | None, new: dict, declared: list[str] | None = None) -> dict:
    """{'lines': [...], 'undeclared': [...], 'changed': bool}. `declared`: refs / net names the author said it meant to touch;
    when given, every change touching something else is reported as UNDECLARED."""
    if not old:
        return {"lines": [], "undeclared": [], "changed": False, "first": True}
    po, pn, no, nn = _parts(old), _parts(new), _nets(old), _nets(new)
    lines: list[tuple[str, set]] = []      # (text, things touched)
    pin_net_o = {p: n for n, ps in no.items() for p in ps}
    pin_net_n = {p: n for n, ps in nn.items() for p in ps}

    def conn(c_map, ref):       # connectivity signature of a part: {pin -> frozenset(other pins on the net)}
        return {p: frozenset(x for x in ps if not x.startswith(ref + ".")) for ps in c_map.values() for p in ps if p.startswith(ref + ".")}
    removed, added = sorted(set(po) - set(pn)), sorted(set(pn) - set(po))
    renamed = {}
    for r in list(removed):
        for a in list(added):
            if po[r] == pn[a] and a not in renamed.values():
                # same lib/value and the same neighbours (modulo the rename itself)
                co = {p.split(".")[1]: {x.replace(r + ".", a + ".") for x in s} for p, s in conn(no, r).items()}
                cn = {p.split(".")[1]: set(s) for p, s in conn(nn, a).items()}
                if co == cn:
                    renamed[r] = a
                    break
    for r, a in renamed.items():
        lines.append((f"RENAMED part {r} -> {a} ({po[r][0]} {po[r][1]}); connectivity unchanged", {r, a}))
    for r in removed:
        if r not in renamed:
            lines.append((f"DROPPED part {r} ({po[r][0]} {po[r][1]})", {r}))
    for a in added:
        if a not in renamed.values():
            lines.append((f"ADDED part {a} ({pn[a][0]} {pn[a][1]})", {a}))
    for r in sorted(set(po) & set(pn)):
        if po[r][0] != pn[r][0]:
            lines.append((f"CHANGED part {r}: lib {po[r][0]} -> {pn[r][0]}", {r}))
        elif po[r][1] != pn[r][1]:
            lines.append((f"CHANGED part {r}: value {po[r][1]!r} -> {pn[r][1]!r}", {r}))
    ren_back = {a: r for r, a in renamed.items()}
    # pin moves between nets (by group identity, so a net rename alone is not a connectivity change)
    moved = []
    for p in sorted(set(pin_net_o) | set(pin_net_n)):
        r = p.split(".")[0]
        if r in removed or r in added or r in renamed or r in ren_back:
            continue
        go = no.get(pin_net_o.get(p), frozenset()) - {p}
        gn = nn.get(pin_net_n.get(p), frozenset()) - {p}
        go = frozenset(x for x in go if x.split(".")[0] not in removed)
        gn = frozenset(x for x in gn if x.split(".")[0] not in added)
        if p not in pin_net_o:
            moved.append((p, "unconnected", pin_net_n[p], gn))
        elif p not in pin_net_n:
            moved.append((p, pin_net_o[p], "unconnected", go))
        elif go != gn:
            moved.append((p, pin_net_o[p], pin_net_n[p], gn))
    for p, a, b, _g in moved:
        lines.append((f"RECONNECTED pin {p}: {a} -> {b}", {p.split('.')[0], a, b} - {"unconnected"}))
    for n in sorted(nn):
        olds = sorted(m for m in no if no[m] <= nn[n])
        if len(olds) > 1:
            lines.append((f"MERGED nets {olds} -> {n}", set(olds) | {n}))
    for o in sorted(no):
        parts_in = sorted({n for n in nn if nn[n] & no[o]})
        if len(parts_in) > 1:
            lines.append((f"SPLIT net {o} -> {parts_in}", {o, *parts_in}))
    for o in sorted(no):
        for n in sorted(nn):
            if o != n and no[o] == nn[n] and o not in nn and n not in no:
                lines.append((f"RENAMED net {o} -> {n} (same pins)", {o, n}))
    for n in sorted(set(no) - set(nn)):
        if not any(no[n] & nn[m] for m in nn):
            lines.append((f"DROPPED net {n}", {n}))
    seen, uniq = set(), []
    for t, s in lines:
        if t not in seen:
            seen.add(t)
            uniq.append((t, s))
    und = []
    if declared is not None:
        dec = set(declared)
        und = [t for t, s in uniq if not (s & dec)]
    return {"lines": [t for t, _ in uniq], "undeclared": und, "changed": bool(uniq), "first": False}


def check(old: dict | None, new: dict, declared: list[str] | None = None, pins_of: dict[str, list[str]] | None = None) -> str:
    """Human/agent readable block appended to the set_circuit reply."""
    new = copy.deepcopy(new)
    d, bad = diff(copy.deepcopy(old) if old else None, new, declared), intrinsic_checks(new, pins_of)
    out = ["netlist check (advice only; not a measurement, never passes or fails a requirement):"]
    if d.get("first"):
        out.append("  first circuit: no previous version to diff")
    elif not d["lines"]:
        out.append("  no structural change versus the previous version")
    else:
        out += [f"  {t}" for t in d["lines"]]
        if declared is not None:
            out += [f"  UNDECLARED change (not in your declared list): {t}" for t in d["undeclared"]] or ["  all changes were declared"]
        else:
            out.append("  (pass declare=[refs or net names you meant to change] to have undeclared edits flagged)")
    out += [f"  {b}" for b in bad] or ["  intrinsic checks: no floating nets or unconnected pins"]
    return "\n".join(out)
