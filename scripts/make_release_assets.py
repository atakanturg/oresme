"""Build per-design release archives and registry/index.json.

usage: python scripts/make_release_assets.py [--registry registry] [--out release-assets]
Writes <out>/<id>.tar.gz for each valid design and <registry>/index.json (also copied to <out>).
"""
import argparse
import hashlib
import json
import sys
import tarfile
from pathlib import Path

from oresme.registry import load_registry


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _norm(ti: tarfile.TarInfo) -> tarfile.TarInfo:
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = ""
    ti.mtime = 0
    return ti


def make_archive(d: Path, dst: Path) -> None:
    """Deterministic tar.gz (sorted, zeroed metadata and gzip mtime)."""
    import gzip
    with dst.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w") as t:
        for f in sorted(d.rglob("*")):
            if f.is_file():
                t.add(f, arcname=f"{d.name}/{f.relative_to(d).as_posix()}", recursive=False, filter=_norm)


def build(registry: Path, out: Path) -> dict:
    ok, bad = load_registry(registry)
    if bad:
        raise SystemExit("invalid designs: " + ", ".join(bad))
    out.mkdir(parents=True, exist_ok=True)
    entries = []
    for m in sorted(ok, key=lambda x: x["id"]):
        d: Path = m["_dir"]
        arc = out / f"{m['id']}.tar.gz"
        make_archive(d, arc)
        prev = sorted((d / "renders").glob("preview_*.png")) if (d / "renders").is_dir() else []
        iso = d / "renders" / "preview_iso.png"
        prev_p = iso if iso.exists() else (prev[0] if prev else None)
        glb = d / "renders" / "model.glb"
        entries.append({
            "id": m["id"], "title": m["title"], "evidence_class": m["evidence_class"],
            "license": m["license"], "harness_hash": m["harness_hash"],
            "size": arc.stat().st_size, "archive": arc.name, "sha256": sha256(arc),
            "preview_png": f"{m['id']}/{prev_p.relative_to(d).as_posix()}" if prev_p else None,
            "glb": f"{m['id']}/renders/model.glb" if glb.exists() else None,
        })
    index = {"schema": 1, "designs": entries}
    text = json.dumps(index, indent=1) + "\n"
    (registry / "index.json").write_text(text)
    (out / "index.json").write_text(text)
    return index


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", type=Path, default=Path("registry"))
    ap.add_argument("--out", type=Path, default=Path("release-assets"))
    a = ap.parse_args(argv)
    idx = build(a.registry, a.out)
    print(f"{len(idx['designs'])} archives in {a.out}; wrote {a.registry / 'index.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
