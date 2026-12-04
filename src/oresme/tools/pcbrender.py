"""Board renders for the delivery bundle: 3-D top/iso (kicad-cli pcb render, components visible) and a clean 2-D SVG with the zone fills
removed (a copper pour would otherwise hide pads/tracks/parts). Returns {name: path | {"error": msg}}; never raises."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from oresme.tools.kicad import KICAD_CLI


def _strip_zones(txt: str) -> str:
    out, i = [], 0
    while True:
        j = txt.find("\n\t(zone", i)
        if j < 0:
            out.append(txt[i:]); break
        out.append(txt[i:j]); d, k = 0, j + 2
        while k < len(txt):
            d += (txt[k] == "(") - (txt[k] == ")")
            k += 1
            if d == 0:
                break
        i = k
    return "".join(out)


def render_board(pcb: Path, out: Path, timeout: int = 240) -> dict:
    out.mkdir(parents=True, exist_ok=True); res = {}

    def run(args, target: Path, name: str):
        try:
            r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            ok = r.returncode == 0 and target.exists() and target.stat().st_size > 0
            res[name] = str(target) if ok else {"error": (r.stderr or r.stdout)[-200:].strip() or "no output"}
        except (OSError, subprocess.TimeoutExpired) as e:
            res[name] = {"error": str(e)}
    for nm, extra in (("board_top_3d.png", ["--side", "top"]), ("board_iso_3d.png", ["--side", "top", "--rotate", "-45,0,45"])):
        run(["pcb", "render", "-o", str(out / nm), "--width", "1800", "--height", "1300", "--quality", "basic", "--background", "opaque", *extra, str(pcb)], out / nm, nm)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "nozone.kicad_pcb"
        tmp.write_text(_strip_zones(Path(pcb).read_text()))
        run(["pcb", "export", "svg", "--layers", "F.Cu,B.Cu,F.SilkS,F.Fab,Edge.Cuts", "--exclude-drawing-sheet", "--page-size-mode", "2", "-o", str(out / "board_2d.svg"), str(tmp)],
            out / "board_2d.svg", "board_2d.svg")
    return res
