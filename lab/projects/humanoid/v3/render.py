#!/usr/bin/env python3
"""coloured studio renders (iso/hero, front, side) via tools/preview.py machinery; python render.py"""
import json, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "src"))
from build123d import import_step, export_stl
sh = import_step(str(HERE / "export/humanoid_v3.step"))
export_stl(sh, str(HERE / "export/humanoid_v3.stl"))
COL = {"act_*": "#23272e", "*foot*": "#3b4656", "pelvis*": "#3b4656", "waist_*": "#8a94a3", "head_*": "#ecd3bd", "neck*": "#5b6878", "*hiproll*": "#5b6878", "*ankle_link*": "#5b6878",
       "*shoulder_link*": "#5b6878", "*shoulder_plate": "#5b6878", "*hipcap": "#3b4656", "*deltoid": "#e3cdb8", "*_hand_*": "#ecd3bd", "battery": "#f2b134", "controller": "#4aa564", "*": "#e3cdb8"}
(HERE / "export/materials.json").write_text(json.dumps({"default": "PETG", "colors": COL, "finish": {"act_*": [0.85, 0.35], "*": [0.0, 0.5]}}))
subprocess.run([sys.executable, str(ROOT / "src/oresme/tools/preview.py"), str(HERE / "export/humanoid_v3.stl"), str(HERE / "renders/v3"), str(HERE / "export/humanoid_v3.step"), str(HERE / "export/materials.json")], check=False)

# plain front view (camera at +x, looking back), same STL
import pyvista as pv
m = pv.read(str(HERE / "export/humanoid_v3.stl"))
pl = pv.Plotter(off_screen=True, window_size=(900, 1300))
pl.set_background("#c9d3e0", top="#eef1f5")
pl.add_mesh(m, color="#e3cdb8", smooth_shading=True, specular=0.3)
c = m.center
pl.camera_position = [(c[0] + 3200, c[1], c[2]), c, (0, 0, 1)]
pl.camera.parallel_projection = True; pl.camera.parallel_scale = 640
pl.screenshot(str(HERE / "renders/v3_front.png"))
