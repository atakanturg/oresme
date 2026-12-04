"""`python -m oresme.mcp.render design.step out_prefix`: STEP -> STL, then the existing renderers (tools/preview.py studio renders,
tools/preview_fallback.py when VTK/OpenGL is unavailable). Each renderer runs in its own child process so a VTK crash cannot take the
MCP server down. Writes out_prefix_{iso,side,cut[,exploded]}.png. Renders are a viewing aid, never a measurement."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def main(step: str, prefix: str) -> int:
    from build123d import export_stl, import_step
    out = Path(prefix)
    stl = out.with_name("model.stl")
    export_stl(import_step(step), str(stl))
    mats = Path(step).with_name("materials.json")
    args = [str(stl), str(out), step] + ([str(mats)] if mats.exists() else [])
    try:
        subprocess.run([sys.executable, str(TOOLS / "preview.py"), *args], capture_output=True, timeout=240, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    missing = [v for v in ("iso", "side", "cut") if not out.with_name(f"{out.name}_{v}.png").exists()]
    if missing:
        subprocess.run([sys.executable, str(TOOLS / "preview_fallback.py"), str(stl), str(out), ",".join(missing)],
                       capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    return 0 if list(out.parent.glob(f"{out.name}_*.png")) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
