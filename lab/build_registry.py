"""Populate registry/ with delivery bundles from existing lab outputs. Idempotent: skips bundles that already exist (never overwrites).
Run: .venv/bin/python lab/build_registry.py   then   oresme registry validate registry && oresme gallery build registry --out registry-gallery"""
from pathlib import Path
from oresme import bundle

ROOT = Path(__file__).resolve().parents[1]
L = ROOT / "lab"
R = ROOT / "registry"
RUNS = {p.name.rsplit("-", 1)[0]: p for p in (L / "runs").iterdir() if p.is_dir()}
H = L / "projects" / "humanoid" / "complex"
ITEMS = [
    (H / "hand", "humanoid-hand", "Humanoid hand (tendon-driven, 56 parts)"),
    (H / "head_neck", "humanoid-head-neck", "Humanoid head and neck"),
    (H / "waist", "humanoid-waist", "Humanoid waist"),
    (L / "showpieces" / "planetary_gearbox", "planetary-gearbox", "Planetary gearbox"),
    (L / "showpieces" / "pantilt_gimbal", "pantilt-gimbal", "Pan-tilt gimbal"),
    (L / "showpieces" / "robot_arm_6axis", "robot-arm-6axis", "6-axis robot arm"),
    (L / "showpieces" / "inline4_engine", "inline4-engine", "Inline-4 engine"),
    (L / "showpieces" / "quadcopter_450", "quadcopter-450", "450 mm quadcopter"),
    (RUNS["bridge-rectifier-v1-r10-codex-build-r3"], "circuit-bridge-rectifier", "Full-wave bridge rectifier, 12 V-peak, 120 ohm"),
    (RUNS["ce-amp-v1-codex-build"], "circuit-ce-amplifier", "Single-NPN common-emitter amplifier"),
    (RUNS["lossy-integrator-v2-codex-default"], "circuit-lossy-integrator", "Lossy integrator (op-amp)"),
    (RUNS["maxflat-lowpass-2nd-v2-codex-default"], "circuit-maxflat-lowpass", "Maximally-flat 2nd-order low-pass"),
    (RUNS["noninv-gain-11-v2-codex-default"], "circuit-noninv-gain-11", "Non-inverting amplifier, gain 11"),
]
if __name__ == "__main__":
    for src, id_, title in ITEMS:
        out = R / id_
        if out.exists():
            print("skip", id_); continue
        m = bundle.assemble(src, out, id=id_, title=title)
        print(id_, m["evidence_class"], len(m["files"]), "files", len(m["missing"]), "missing")
