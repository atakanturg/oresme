from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

from . import detect

from oresme.tools.kicad import KICAD_CLI   # macOS app path, else kicad-cli on PATH
FREECAD_APP = "/Applications/FreeCAD.app"
PRUSA_APP = "/Applications/Original Prusa Drivers/PrusaSlicer.app"
FREECADCMD = FREECAD_APP + "/Contents/Resources/bin/freecadcmd"
PY_DEPS = {"build123d": "build123d", "trimesh": "trimesh", "numpy": "numpy", "scipy": "scipy", "sympy": "sympy",
           "gmsh": "gmsh", "skfem": "scikit-fem", "pint": "pint"}


def _hint(mac: str, linux: str, other: str = "") -> str:
    return mac if sys.platform == "darwin" else (linux if sys.platform.startswith("linux") else other or mac)


def run_checks(detect_fn=detect.detect_all) -> list[tuple[str, str, str, str]]:
    """Rows of (name, status, detail, fix). status: ok | FAIL | optional."""
    rows = []
    kc = Path(KICAD_CLI).exists()
    rows.append(("KiCad", "ok" if kc else "FAIL", KICAD_CLI if kc else "kicad-cli not found",
                 "" if kc else _hint("install KiCad 10 from https://www.kicad.org/download/macos/ into /Applications", "Ubuntu: follow https://www.kicad.org/download/details/ubuntu/ and sudo apt install kicad kicad-symbols kicad-footprints")))
    fc = Path(FREECAD_APP).exists() or shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
    rows.append(("FreeCAD", "ok" if fc else "FAIL", (FREECAD_APP if Path(FREECAD_APP).exists() else str(fc)) if fc else "FreeCAD not found",
                 "" if fc else _hint("install FreeCAD from https://www.freecad.org/downloads.php into /Applications", "sudo apt install freecad (or the AppImage / flatpak org.freecad.FreeCAD)")))
    ng = shutil.which("ngspice")
    rows.append(("ngspice", "ok" if ng else "FAIL", ng or "not on PATH", "" if ng else _hint("brew install ngspice", "sudo apt install ngspice  (Fedora: sudo dnf install ngspice)")))
    dk = shutil.which("docker")
    rows.append(("Docker", "ok" if dk else "optional", dk or "not installed (optional)", "" if dk else _hint("optional: https://docs.docker.com/desktop/", "optional: https://docs.docker.com/engine/install/ (needed for --sandbox docker)")))
    py_ok = sys.version_info >= (3, 11)
    rows.append(("python", "ok" if py_ok else "FAIL", sys.version.split()[0], "" if py_ok else "Oresme needs Python >= 3.11 (pipx install --python python3.12 oresme)"))
    ps = shutil.which("prusa-slicer") or shutil.which("PrusaSlicer") or (PRUSA_APP if Path(PRUSA_APP).exists() else None)
    rows.append(("PrusaSlicer", "ok" if ps else "optional", ps or "not found (print time/filament fall back to estimates)",
                 "" if ps else ("optional: https://www.prusa3d.com/page/prusaslicer_424/ " + _hint("", "(Linux: AppImage or flatpak com.prusa3d.PrusaSlicer; put prusa-slicer on PATH)")).strip()))
    mj = importlib.util.find_spec("mujoco") is not None
    rows.append(("python:mujoco", "ok" if mj else "optional", "importable" if mj else "missing (motion/robot sim disabled)",
                 "" if mj else 'pip install "oresme[sim]"'))
    for mod, pkg in PY_DEPS.items():
        ok = importlib.util.find_spec(mod) is not None
        rows.append((f"python:{mod}", "ok" if ok else "FAIL", "importable" if ok else "missing",
                     "" if ok else f'{sys.executable} -m pip install "{pkg}"  (or: pip install "oresme[cad]")'))
    infos = detect_fn()
    for i in infos:
        if i.usable and i.auth == "ok":
            rows.append((f"provider:{i.name}", "ok", "ready" + (f" ({len(i.models)} models)" if i.models else ""), ""))
        elif i.usable:
            rows.append((f"provider:{i.name}", "ok", "found (sign-in status unknown)", ""))
        else:
            rows.append((f"provider:{i.name}", "optional" if any(x.usable for x in infos) else "FAIL",
                         "not ready" if i.found else "not found", i.note))
    return rows


def render(rows) -> str:
    w = max(len(r[0]) for r in rows)
    lines = [f"{'CHECK':<{w}}  STATUS    DETAIL"]
    for name, st, detail, fix in rows:
        lines.append(f"{name:<{w}}  {st:<8}  {detail}")
        if fix:
            lines.append(f"{'':<{w}}  {'':<8}  fix: {fix}")
    return "\n".join(lines)


def run_doctor(detect_fn=detect.detect_all, out=print) -> int:
    rows = run_checks(detect_fn)
    out(render(rows))
    bad = [r for r in rows if r[1] == "FAIL"]
    out("\nAll required checks passed." if not bad else f"\n{len(bad)} check(s) failed; apply the fix hints above.")
    return 1 if bad else 0
