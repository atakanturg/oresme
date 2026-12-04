# Dev environment

Python (venv): `python3 -m venv .venv && .venv/bin/pip install -e '.[dev,cad,sim,firmware]'`

System tools (Homebrew): uv, cmake, ngspice, openscad, gmsh; casks: kicad, freecad.
Containers (Docker): ROS 2 / Gazebo / MoveIt run in Linux images, as native macOS support is poor.
Providers: `claude` CLI, `ollama` (local), `codex` CLI (npm @openai/codex, optional).

## Tool paths (macOS)
- kicad-cli: /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli (KiCad 10.0.7, copied from the cask DMG; the cask's
  postflight needs sudo, which is not required for CLI use)
- FreeCADCmd: /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd (1.1.4)
- KiCad libraries: /Applications/KiCad/KiCad.app/Contents/SharedSupport/{symbols,footprints,3dmodels}
