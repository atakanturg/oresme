"""python lab/projects/humanoid/complex/export_all.py <hand|head_neck|waist> : export_project (STEP/GLB/STL/URDF/renders/print) + coupled-synergy motion GIFs.
Run check.py first (it writes materials.json / parts.json / mech.json)."""
import json, subprocess, sys, shutil
from pathlib import Path
from oresme.export import export_project

HERE = Path(__file__).parent
name = sys.argv[1]
d = HERE / name
r = export_project(d)
bad = {k: v for k, v in r["files"].items() if not isinstance(v, str)}
print("exported", len(r["files"]), "files; failures:", bad)
out = d / "export"
mech = json.loads((out / "mech.json").read_text())
poses = json.loads((d / "poses.json").read_text()) if (d / "poses.json").exists() else None
SYN = {"hand": ("middle_mcp", "power_grip_60mm", 60.0, "motion_grasp.gif"),
       "head_neck": ("neck_yaw", None, 70.0, "motion_look.gif"),
       "waist": ("waist_yaw", None, 50.0, "motion_waist.gif")}[name]
drv, pose_name, hi, gif = SYN
K = {}
if name == "hand":
    P = json.loads((d / "poses.json").read_text())[pose_name]
    base = P[drv]
    K = {j: v / base for j, v in P.items() if j != drv and not j.startswith("wrist")}
elif name == "head_neck":
    K = {"neck_pitch": -0.25, "neck_roll": 0.2, "eye_L_yaw": 0.35, "eye_R_yaw": 0.35, "eye_L_pitch": 0.2, "eye_R_pitch": 0.2,
         "eye_L_upper_lid": -0.1, "eye_R_upper_lid": -0.1, "jaw": 0.3}
else:
    K = {"waist_pitch": 0.5, "waist_roll": -0.3}
m2 = json.loads(json.dumps(mech))
m2["drive"] = {"joint": drv}
for j in m2["joints"]:
    if j["name"] in K:
        j["type"] = "coupled"; j["law"] = {"kind": "linear", "terms": {drv: K[j["name"]]}, "out": "revolute", "of": drv}; j["of"] = drv
        j.pop("range", None)
    if j["name"] == drv:
        j["range"] = [0.0 if name != "waist" else -hi, hi]
(out / "mech_synergy.json").write_text(json.dumps(m2, indent=1))
rr = subprocess.run([sys.executable, "-m", "oresme.tools._motion_anim", str(out / "model.step"), str(out / "mech_synergy.json"), str(out / gif)],
                    capture_output=True, text=True, timeout=900)
print("gif", (out / gif).exists(), rr.stderr[-300:])
