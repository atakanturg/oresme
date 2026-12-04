"""Minimal KiCad s-expression reader: enough to pull symbols and pins out of .kicad_sym libraries."""
from __future__ import annotations

import re

from .kicad import KICAD_DATA

SYMDIR = KICAD_DATA / "symbols"
_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse(text: str):
    toks = _TOK.findall(text)
    pos = 0

    def node():
        nonlocal pos
        t = toks[pos]
        if t == "(":
            pos += 1
            out = []
            while toks[pos] != ")":
                out.append(node())
            pos += 1
            return out
        pos += 1
        return t[1:-1].replace('\\"', '"') if t.startswith('"') else t

    return node()


def find_symbol_text(lib: str, name: str) -> str:
    """Raw text of one top-level symbol block (balanced) from SYMDIR/<lib>.kicad_sym. A derived symbol (`extends`) is
    flattened onto its parent's geometry and pins so it embeds standalone."""
    txt = _symbol_text(lib, name)
    m = re.search(r'\(extends "([^"]+)"\)', txt)
    if not m:
        return txt
    parent = find_symbol_text(lib, m.group(1))
    parent = parent.replace(f'(symbol "{m.group(1)}"', f'(symbol "{name}"', 1)
    return parent.replace(f'(symbol "{m.group(1)}_', f'(symbol "{name}_')


def _symbol_text(lib: str, name: str) -> str:
    src = (SYMDIR / f"{lib}.kicad_sym").read_text()
    m = re.search(r'^\t\(symbol "' + re.escape(name) + r'"', src, re.M)
    if not m:
        raise KeyError(f"symbol {lib}:{name} not found")
    depth, i = 0, m.start()
    while True:
        c = src[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[m.start():i + 1]
        elif c == '"':
            i = src.index('"', i + 1)
            while src[i - 1] == "\\":
                i = src.index('"', i + 1)
        i += 1


def _walk(n, key):
    if isinstance(n, list):
        if n and n[0] == key:
            yield n
        for c in n:
            yield from _walk(c, key)


def symbol_pins(lib: str, name: str):
    """[(number, name, electrical_type, x, y, angle)] in symbol coordinates (Y up)."""
    tree = parse(find_symbol_text(lib, name))
    if any(isinstance(c, list) and c and c[0] == "extends" for c in tree):
        raise NotImplementedError(f"{lib}:{name} extends another symbol; use the base symbol")
    pins = []
    for p in _walk(tree, "pin"):
        at = next(c for c in p if isinstance(c, list) and c[0] == "at")
        nm = next(c for c in p if isinstance(c, list) and c[0] == "name")[1]
        num = next(c for c in p if isinstance(c, list) and c[0] == "number")[1]
        pins.append((num, nm, p[1], float(at[1]), float(at[2]), float(at[3])))
    return pins
