"""Evidence-contamination controls for blind comparison.

1. The builder never receives reference identifiers, paths, URLs or file hashes (checked on everything it saw and wrote).
2. The brief is written from a public spec sheet, never from the reference geometry.
3. Builder runs tool-less in an empty directory (providers: isolated=True); references live outside it.
4. Memorisation risk is irreducible for famous public designs, so each task carries a rating and a perturbed variant.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_tree(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        # Runtime bytecode/test caches change merely by importing or running
        # frozen source; they are not part of the measured implementation.
        if (p.is_file() and ".oresme" not in p.parts
                and not any(part in {"__pycache__", ".pytest_cache"} for part in p.parts)
                and p.suffix.lower() not in {".pyc", ".pyo"}):
            h.update(str(p.relative_to(root)).encode())
            h.update(sha256_file(p).encode())
    return h.hexdigest()


@dataclass
class Taint:
    token: str
    where: str


def reference_tokens(ref_id: str, ref_name: str, urls: list[str], file_hashes: list[str], filenames: list[str]) -> list[str]:
    toks = {ref_id, ref_name, *filenames, *(h[:12] for h in file_hashes)}
    for u in urls:
        m = re.match(r"https?://([^/]+)/(.*)", u)
        if m:
            toks.add(u)
            toks.update(x for x in m.group(2).split("/") if len(x) > 5)
    return sorted(t for t in toks if t and len(t) >= 5)


def audit(texts: dict[str, str], tokens: list[str]) -> list[Taint]:
    """texts: label -> everything the builder saw or produced (brief, prompts, scripts, transcript)."""
    out = []
    for where, text in texts.items():
        low = text.lower()
        out += [Taint(t, where) for t in tokens if t.lower() in low]
    return out
