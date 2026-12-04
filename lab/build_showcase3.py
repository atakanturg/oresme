"""Gallery of the newest complex builds. Honest labels: what is hand-authored, what passed which gate, what is NOT proven."""
import base64, html, runpy
from pathlib import Path
L = Path(__file__).parent
js = (L.parent / "src/oresme/app/static/model-viewer.min.js").read_text()
def glb(p): return "data:model/gltf-binary;base64," + base64.b64encode((L / p).read_bytes()).decode()
def viewer(p): return f'<model-viewer src="{glb(p)}" camera-controls auto-rotate shadow-intensity="1" exposure="1.1" style="width:100%;height:420px;background:#1a2430;border-radius:8px"></model-viewer>'
def img(p, cap=""): return f'<figure><img src="../{p}" loading="lazy"><figcaption>{html.escape(cap)}</figcaption></figure>'
def card(title, badges, body, links=""):
    b = "".join(f'<span class="b {c}">{html.escape(t)}</span>' for t, c in badges)
    return f'<article class="card"><h2>{html.escape(title)}</h2>{b}{body}<div class="links">{links}</div></article>'
def a(h, t): return f'<a href="../{h}">{html.escape(t)}</a>'
S = "showcase2"
import json
_o = L / "projects/humanoid/organic"
_r = json.loads((_o / "sim/results.json").read_text()) if (_o / "sim/results.json").exists() else None
organic_card = []
if _r:
    _w = _r["simulation"]["walk"]
    organic_card = [card("Unified humanoid, organic shells (v2)", [("HAND-AUTHORED MODEL", "w"), ("MuJoCo: stands, %d/6 unstable steps" % _w["stable_steps"], "w"), ("not built or measured", "r")],
      viewer("projects/humanoid/organic/export/humanoid_organic_coloured.glb")
      + img("projects/humanoid/organic/renders/organic_hero.png", "Same joints, actuators and mates as v1; boxy chassis wrapped in lofted hollow skins (head, hands, shaped torso/limbs). Two-tone: skin shells vs graphite joint housings / feet; actuators dark.")
      + img("projects/humanoid/organic/renders/organic_exploded.png", "Exploded: skin + frame parts, actuators (black) pulled out, electronics forward")
      + "<p>%.2f kg (v1 %.2f kg): hollow 1.6 mm PETG skins over the unchanged frames; COM %.1f cm below the pelvis origin (v1 %.1f). Interference 0 by pairwise boolean. Not organic everywhere: wide torso / thin legs are forced by the v1 joint layout.</p>" % (_r["mass"]["total_kg"], _r["unified_reference"]["mass_kg"], -100 * _r["mass"]["com_pelvis_frame_m"][2], -100 * _r["unified_reference"]["com_m"][2]),
      a("projects/humanoid/organic/print_plan.md", "Print plan") + a("projects/humanoid/organic/export/humanoid_unified.step", "STEP") + a("projects/humanoid/organic/export/humanoid_unified.urdf", "URDF") + a("projects/humanoid/organic/export/humanoid_unified_mujoco.xml", "MJCF"))]
v3_cards = []
_v3 = L / "projects/humanoid/v3"
if (_v3 / "checks.json").exists():
    _status = runpy.run_path(str(_v3 / "evaluate.py"))["evaluate"]()
    (_v3 / "status.json").write_text(json.dumps(_status, indent=2) + "\n")
    _ok = _status["status"] == "verified_in_model"
    _badge = "VERIFIED in model (interference 0 at stated joint limits)" if _ok else "BLOCKED: collisions and support checks"
    v3_cards.append(card("Proportion-first humanoid v3" + ("" if _ok else " (unfinished)"), [(_badge, "w" if _ok else "r"), ("software concept, nothing built or measured", "w")],
        img("projects/humanoid/v3/renders/v3_iso.png", "Current proportion study; geometry and support gates govern readiness")
        + img("projects/humanoid/v3/renders/v3_front.png", "Front view")
        + "<p>Neutral interferences: %d; sampled joint sweeps with new collisions: %d/%d. Standing: %s; weight shift: %s; single support: %s. Visual review: %s. Joint ranges are the measured collision-free limits, narrower than nominal. Not ready for motion or fabrication.</p>" % (
            _status.get("neutral_collision_pairs", 0), _status.get("joint_sweep_cases_with_new_collisions", 0),
            _status.get("joint_sweep_cases", 0), _status.get("simulation", {}).get("stands"),
            _status.get("simulation", {}).get("weight_shift_ok"), _status.get("simulation", {}).get("single_support_ok"),
            html.escape(str(_status.get("visual_gate")))),
        a("projects/humanoid/v3/README.md", "Build notes") + a("projects/humanoid/v3/status.json", "Evidence summary") + a("projects/humanoid/v3/checks.json", "Collision details")
        + a("projects/humanoid/v3/sim_results.json", "Simulation results") + a("projects/humanoid/v3/export/humanoid_v3.step", "STEP")))
complex_cards = []
for _n, _t, _d in [("hand", "Humanoid hand + wrist + forearm", "55 parts, 18 pinned revolute joints (18/18 engaged, 0.2 mm clearance), 5 fingers x 3 phalanges, tendon closed form, 6 poses + limit sweep with no interference. 622 g. Servo horns/tendon cord/friction not modelled; forearm is a plain blank."),
    ("head_neck", "Humanoid head + 3-DOF neck + eyes + jaw", "41 parts, 10 pinned joints, gimballed eyes with TPU iris, eyelid, jaw, mics, bearing turret neck. 1270 g. Ranges tightened to avoid interference (roll +-6 deg, jaw 0-8 deg); linkages not modelled."),
    ("waist", "3-DOF waist (ball slewing ring + pitch/roll)", "35 parts, 24-ball slewing ring, 8 mm cross hinges. Yaw ring fails the engagement rule (thin section, accepted exception). 1633 g.")]:
    complex_cards.append(card(_t, [("HAND-AUTHORED MODEL", "w"), ("joint/interference checks pass", "w"), ("not printed or tested", "r")],
        viewer("projects/humanoid/complex/%s/export/model.glb" % _n)
        + img("projects/humanoid/complex/%s/export/preview_iso.png" % _n, "iso")
        + "<p>%s</p>" % _d + a("projects/humanoid/complex/%s/export/PRINT.md" % _n, "Print notes")))
cards = v3_cards + complex_cards + organic_card + [
 card("Unified humanoid v1 boxy (43 parts, mate-assembled)", [("HAND-AUTHORED MODEL", "w"), ("MuJoCo sim: stands, 6-10 unstable steps", "w"), ("not built or measured", "r")],
      viewer("projects/humanoid/unified/export/humanoid_unified.glb")
      + img("projects/humanoid/unified/sim/walk_6_steps.gif", "MuJoCo: 6 steps upright at ~0.07 m/s; zero centre-of-pressure margin, fragile. NOT a walking robot.")
      + img("projects/humanoid/unified/sim/weight_shift.gif", "Weight shift onto each foot")
      + img("projects/humanoid/unified/sim/v0_soft_servo_falls.gif", "Documented failure: soft servos fall")
      + "<p>4.08 kg (PETG solid walls + actuator envelopes), 19 actuated joints, real servo selection from datasheets; the knee violates the 1.5 torque margin with every actuator that fits.</p>",
      a("projects/humanoid/unified/FINDINGS.md", "FINDINGS") + a("projects/humanoid/unified/export/humanoid_unified.step", "STEP") + a("projects/humanoid/unified/export/humanoid_unified_mujoco.xml", "MJCF") + a("projects/humanoid/unified/export/humanoid_unified.urdf", "URDF")),
 card("Humanoid biped lower body (13 solids, 12 joints)", [("HAND-AUTHORED", "w"), ("articulation only, no gait", "w")],
      viewer("projects/humanoid/lower_body/export/model.glb") + img("projects/humanoid/lower_body/motion/alternating_leg_articulation.gif", "Jerk-limited alternating-leg joint sequence (kinematic, collision-checked at 2 deg)"),
      a("projects/humanoid/lower_body/README.md", "Notes & limits")),
 card("Humanoid shoulder + 4-axis arm", [("HAND-AUTHORED", "w")], viewer("projects/humanoid/export/model.glb") + img("projects/humanoid/control/output/humanoid_motion.gif", "Programmed four-joint trajectory"), a("projects/humanoid/README.md", "Notes & limits")),
]
for n, t, d in [("robot_arm_6axis", "6-axis robot arm (91 parts)", "servo housings, turntable bearing, clamshell links, meshing-finger gripper; 0 interference over joint sweeps"),
                ("inline4_engine", "Inline-4 engine (107 parts)", "block, crank, rods, pistons, 8 valves, SOHC; full 360 deg crank sweep, 0 interference; valves are not cam-driven"),
                ("quadcopter_450", "Quadcopter 450 (170 parts)", "carbon plates, 4 outrunners, 10 inch props, battery tray, FC stack; no flight dynamics"),
                ("pantilt_gimbal", "Pan-tilt gimbal (56 parts)", "two brushless outrunners with bearings, yaw bracket, camera"),
                ("planetary_gearbox", "Planetary gearbox 4:1 (31 parts)", "involute gears; the assembly planner found 9 trapped parts (planet/ring clearance) - the model does not assemble as drawn")]:
    cards.append(card(t, [("HAND-AUTHORED MOCK-UP", "w"), ("no FEA / loads", "w")] + ([("assembly flaw found", "r")] if "planetary" in n else []),
                      img(f"{S}/{n}/export/preview_iso.png", d) + img(f"{S}/{n}/export/motion_strip.png", "motion strip"),
                      f'<a href="../{S}/{n}/export/motion.gif">motion.gif</a><a href="../{S}/index.html">interactive viewer (showcase2)</a>'))
demos = "".join(f'<figure class="s"><img src="../motion_demos/{n}/motion.gif" loading="lazy"><figcaption>{n}</figcaption></figure>' for n in ["cam_follower", "geneva_drive", "peaucellier", "watt_sixbar", "stephenson_sixbar", "rack_pinion", "scotch_yoke", "planetary_gear", "belt_drive"])
cards.append(card("Mechanism library (9 closed-form-verified mechanisms)", [("simple CAD: bars and discs", "w")], demos, a("../src/oresme/tools/mech_library.py", "mech_library.py")))
css = ":root{color-scheme:dark}body{margin:0;background:#0c1118;color:#edf3f8;font:15px/1.5 system-ui}main{max-width:1200px;margin:auto;padding:24px}h1{margin:0 0 4px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(520px,1fr));gap:18px}.card{background:#151e29;border:1px solid #29394b;border-radius:10px;padding:14px}h2{font-size:17px;margin:0 0 6px}.b{display:inline-block;font-size:11px;padding:2px 8px;border-radius:10px;margin:0 6px 8px 0;background:#26384b}.b.w{background:#4a3d1a;color:#f5d18a}.b.r{background:#4a1f1f;color:#ff9b9b}img,model-viewer{max-width:100%;border-radius:8px}figure{margin:8px 0}figcaption{font-size:12px;color:#a7b6c5}.s{display:inline-block;width:32%}.links a{margin-right:12px;color:#9bc8ff;font-size:13px}"
(L / "showcase3").mkdir(exist_ok=True)
(L / "showcase3/index.html").write_text(f'<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Oresme: newest builds</title><script type="module">{js}</script><style>{css}</style><main><h1>Oresme: newest builds</h1><p style="color:#a7b6c5">Hand-authored models are labelled. Simulation passing is not a claim that anything works on hardware; nothing here has been built or measured.</p><div class="grid">{"".join(cards)}</div></main>')
print(L / "showcase3/index.html")
