#!/usr/bin/env python3
"""v3 concept matrix + hand-calc backers, validated with oresme.harness.playbook.concept_defects. Writes concept.json.
Fixed inputs: H=1.15 m figure, 8 kg budget target, actuators from ../organic/actuators.json (rated = ASSUMED continuous for Dynamixel)."""
import json, math, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "src"))
from oresme.harness.playbook import concept_defects
ACT = {a["id"]: a for a in json.loads((HERE.parent / "organic/actuators.json").read_text())["actuators"]}
g = 9.81
H, M_TOT, L_T = 1.15, 8.0, 0.2445 * 1.15 * 1.0   # thigh ~0.245H = 0.282 m
SIN15 = math.sin(math.radians(15))

def _alt(name, summary, scores, expr, inputs, rejected=""):
    d = dict(name=name, summary=summary, scores=scores, calc=dict(expr=expr, inputs=inputs))
    if rejected: d["rejected_reason"] = rejected
    return d

crit = [dict(name="proportion_fidelity", weight=5), dict(name="torque_margin", weight=4), dict(name="mass_vs_8kg", weight=3),
        dict(name="buildability", weight=3), dict(name="fit_in_canon_envelope", weight=4)]

# hand calcs (all inputs sourced above / in actuators.json):
#  knee/hip static torque in single support, 15 deg shank/thigh tilt: tau = (M - m_leg_below) g L sin15
tau_knee = (M_TOT - 1.4) * g * L_T * SIN15            # N.m
tau_arm = 0.55 * g * 0.17                               # arm of 0.55 kg, COM 0.17 m, horizontal
alts = [
 _alt("compact-cluster-shoulder", "Roll XM430 + pitch XM540 clustered in an outboard shoulder cap (deltoid) on a slim 230 mm chest; 5-DOF legs with AK70-10 hip/knee, AK60-6 hip roll stacked in the pelvis; neck yaw in the chest, pitch XM430 inside a 52 mm neck column.",
      {"proportion_fidelity": 8, "torque_margin": 7, "mass_vs_8kg": 5, "buildability": 8, "fit_in_canon_envelope": 7},
      "rated/(req)", {"rated": ACT["AK70-10"]["rated_torque_nm"], "req": tau_knee}),
 _alt("remote-motor-linkage-shoulder", "Shoulder motors inside the chest driving the upper arm through a pushrod/four-bar pair (r=25 mm lever); knee AK70-10 relocated into the thigh and driven by a belt so the knee stays slim.",
      {"proportion_fidelity": 9, "torque_margin": 5, "mass_vs_8kg": 4, "buildability": 3, "fit_in_canon_envelope": 6},
      "tau_arm/r", {"tau_arm": tau_arm, "r": 0.025},
      "Loses on buildability: pushrod/belt backlash and 6 extra bearings per side; belt knee adds 0.25 kg per leg."),
 _alt("tendon-shoulder-3axis-hip", "Tendon (Dyneema) driven shoulders with motors in a deepened chest and a 3-axis hip (yaw, roll, pitch). Slimmest limbs; chest depth rises 40 percent.",
      {"proportion_fidelity": 6, "torque_margin": 6, "mass_vs_8kg": 3, "buildability": 4, "fit_in_canon_envelope": 3},
      "tau_arm/r", {"tau_arm": tau_arm, "r": 0.015},
      "Loses on fit_in_canon_envelope: 3-axis hip stack raises the pelvis to 0.70 H and chest depth breaks canon 0.13 H; 6 motors in torso exceed the 8 kg budget."),
]
inn = dict(contradiction="Human proportions need slim joints but real actuators (AK70-10, 90 mm dia) are fatter than a canon thigh; improving torque margin worsens limb thickness.",
           principle="Segmentation / nesting: put the large actuators exactly where the human anatomy is thickest (hip, thigh-top, knee cap) and keep forearm and neck to 34 mm-class servos.",
           simpler="Drop the hip-yaw joint (use the waist yaw for turning) and the wrist joint: 10x simpler pelvis stack; adopted.",
           prior_art=["ext:Berkeley Humanoid Lite / Dynamixel OP3 leg layouts", "finger_gripper"])
c = dict(criteria=crit, alternatives=alts, chosen="compact-cluster-shoulder", innovation=inn)
d = concept_defects(c)
if __name__ == "__main__":
    print("defects:", d)
    c["hand_calcs"] = dict(
        tau_knee_single_support_nm=round(tau_knee, 2), tau_arm_horizontal_nm=round(tau_arm, 2),
        knee_AK70_rated_margin=round(ACT["AK70-10"]["rated_torque_nm"] / tau_knee, 2), knee_AK70_peak_margin=round(ACT["AK70-10"]["stall_torque_nm"] / tau_knee, 2),
        arm_XM540_rated_margin=round(ACT["XM540-W270"]["rated_torque_nm"] / tau_arm, 2), note="rated for Dynamixel is an ASSUMED 1/3 stall; AK values from retailer table")
    (HERE / "concept.json").write_text(json.dumps(c, indent=1)); print(json.dumps(c["hand_calcs"]))
