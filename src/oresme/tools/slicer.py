"""Real slicer integration (PrusaSlicer CLI). Output numbers are SIMULATED evidence (the slicer's own planner), not measurements
of a printed part. OrcaSlicer/CuraEngine are detected and reported but have no adapter yet (their profile formats differ)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

PROFILES = Path(__file__).parent / "print_profiles"
_CANDIDATES = {
    "prusa": ["prusa-slicer", "PrusaSlicer", "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer", "~/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"],
    "orca": ["orca-slicer", "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer", "~/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"],
    "cura": ["CuraEngine", "/Applications/UltiMaker Cura.app/Contents/Frameworks/CuraEngine"],
}


def find_slicer() -> tuple[str, str] | None:
    """(kind, path) of the first usable slicer: $ORESME_SLICER, then PrusaSlicer, OrcaSlicer, CuraEngine."""
    env = os.environ.get("ORESME_SLICER")
    if env and Path(env).exists():
        return ("prusa" if "rusa" in env else "other", env)
    for kind, names in _CANDIDATES.items():
        for n in names:
            p = shutil.which(n) or (str(Path(n).expanduser()) if Path(n).expanduser().exists() else None)
            if p:
                return kind, p
    return None


def usable_slicer() -> str | None:
    f = find_slicer()
    return f[1] if f and f[0] == "prusa" else None


def parse_gcode(text: str) -> dict:
    """Stats from PrusaSlicer G-code: time (normal mode), filament length/mass/volume, layers, extrusion per ;TYPE (relative E)."""
    def num(rx):
        m = re.search(rx, text)
        return float(m.group(1)) if m else None
    t = re.search(r"; estimated printing time \(normal mode\) = (.+)", text)
    sec = 0.0
    if t:
        for v, u in re.findall(r"(\d+)([dhms])", t.group(1)):
            sec += int(v) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
    dia = num(r"; filament_diameter = ([\d.]+)") or 1.75
    area = np.pi * dia ** 2 / 4
    by_type: dict[str, float] = {}
    cur = "none"
    for ln in text.splitlines():
        if ln.startswith(";TYPE:"):
            cur = ln[6:].strip()
        elif ln.startswith(("G1 ", "G0 ")) and " E" in ln:
            m = re.search(r" E(-?[\d.]+)", ln)
            if m and float(m.group(1)) > 0:
                by_type[cur] = by_type.get(cur, 0.0) + float(m.group(1))
    tot = sum(by_type.values()) or 1.0
    sup = sum(v for k, v in by_type.items() if "upport" in k)
    dens = num(r"; filament_density = ([\d.]+)") or 1.24
    mm = num(r"; filament used \[mm\] = ([\d.]+)") or 0.0
    cm3 = num(r"; filament used \[cm3\] = ([\d.]+)") or mm * area / 1000
    return {"time_min": sec / 60.0, "filament_mm": mm, "filament_cm3": cm3, "filament_g": cm3 * dens,
            "layers": text.count(";LAYER_CHANGE"), "support_fraction": sup / tot, "support_g": sup * area / 1000 * dens,
            "extrusion_by_type": {k: round(v * area / 1000, 3) for k, v in by_type.items()}}


def slice_mesh(mesh_oriented, out_dir: Path, material: str = "PLA", layer_h: float = 0.2, infill: float = 0.15, supports: bool = True,
               walls: int | None = None, name: str = "model", timeout: int = 180) -> dict:
    """Slice an ALREADY ORIENTED (z-up, on bed) trimesh. Writes <name>.gcode, <name>.3mf (PrusaSlicer project with config) and
    <name>_oriented.stl into out_dir. Returns {"ok", "stats", "files", "slicer", "error"}; never raises for slicer problems."""
    sl = usable_slicer()
    if not sl:
        return {"ok": False, "error": "no supported slicer installed (PrusaSlicer CLI); `brew install --cask prusaslicer`", "slicer": find_slicer()}
    out_dir = Path(out_dir).resolve(); out_dir.mkdir(parents=True, exist_ok=True)
    stl = out_dir / f"{name}_oriented.stl"
    mesh_oriented.export(stl)
    prof = ["--load", str(PROFILES / "base_0.4.ini"), "--load", str(PROFILES / f"{material if (PROFILES / (material + '.ini')).exists() else 'PLA'}.ini")]
    common = ["--layer-height", f"{layer_h:g}", "--fill-density", f"{round(infill * 100)}%", "--center", "110,110",
              "--support-material" if supports else "--no-support-material"] + (["--perimeters", str(walls)] if walls else [])
    if supports:
        common += ["--support-material-auto"]
    res = {"ok": False, "slicer": sl, "files": {}}
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "HOME": os.environ.get("HOME", "")}   # slicer may write ~/Library/Application Support/PrusaSlicer
        try:
            g = out_dir / f"{name}.gcode"
            r = subprocess.run([sl, *prof, *common, "--export-gcode", "-o", str(g), str(stl)], capture_output=True, text=True,
                               timeout=timeout, stdin=subprocess.DEVNULL, env=env, cwd=td)
            if r.returncode or not g.exists():
                res["error"] = (r.stderr or r.stdout)[-400:]
                return res
            res["stats"] = parse_gcode(g.read_text(errors="ignore"))
            res["files"]["gcode"] = g.name
            t3 = out_dir / f"{name}.3mf"
            r = subprocess.run([sl, *prof, *common, "--export-3mf", "-o", str(t3), str(stl)], capture_output=True, text=True,
                               timeout=timeout, stdin=subprocess.DEVNULL, env=env, cwd=td)
            if t3.exists() and t3.stat().st_size:
                res["files"]["3mf"] = t3.name
            res["files"]["stl"] = stl.name
            res["ok"] = True
        except (OSError, subprocess.TimeoutExpired) as e:
            res["error"] = str(e)
    return res


def slice_measurements(stats: dict, tag: str = "PrusaSlicer headless slice") -> list[Measurement]:
    S = Evidence.SIMULATED
    return [Measurement("print_time_min", stats["time_min"], S, tag + " (planner estimate, default acceleration profile)"),
            Measurement("filament_g", stats["filament_g"], S, tag), Measurement("filament_m", stats["filament_mm"] / 1000, S, tag),
            Measurement("layer_count", float(stats["layers"]), S, tag), Measurement("sliced_support_fraction", stats["support_fraction"], S, tag + " (share of extruded volume)")]
