#!/usr/bin/env python3
"""Render a robot.json + planned joint CSV against labelled CAD STEP solids.

The animation uses the same neutral-pose transform convention as Oresme's
robot_checker: T(q) @ inv(T(0)) moves each CAD solid from its STEP pose.
This is a rigid-body visualization of an offline command reference, not a
physics or hardware simulation.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))
from oresme.tools import robot as rb  # noqa: E402

PALETTE = ["#4f8fd6", "#e07b39", "#4fb286", "#b574d6", "#d9566f", "#e2c044", "#5bc0cf", "#8c9aa8"]


def read_trajectory(path: Path, names: list[str], frames: int) -> tuple[np.ndarray, np.ndarray]:
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) < 2:
        raise ValueError(f"trajectory CSV needs at least two samples: {path}")
    required = ["time_s", *(f"{n}_position_deg" for n in names)]
    missing = [c for c in required if c not in rows[0]]
    if missing:
        raise ValueError(f"trajectory CSV missing columns: {missing}")
    t = np.asarray([float(r["time_s"]) for r in rows])
    q = np.asarray([[float(r[f"{n}_position_deg"]) for n in names] for r in rows])
    if not np.isfinite(t).all() or not np.isfinite(q).all() or np.any(np.diff(t) <= 0):
        raise ValueError("trajectory time and joint positions must be finite; time must increase strictly")
    ix = np.unique(np.linspace(0, len(rows) - 1, min(frames, len(rows))).round().astype(int))
    return t[ix], q[ix]


def load_meshes(step: Path, robot: dict) -> list[dict]:
    try:
        from build123d import import_step
    except ImportError as e:
        raise RuntimeError("build123d is required; run with the repository .venv Python") from e
    if not step.is_file():
        raise FileNotFoundError(f"STEP assembly not found: {step}")
    solids = list(import_step(str(step)).solids())
    links = [l for l in robot.get("links", []) if "solid" in l]
    if not links:
        raise ValueError("robot.json needs CAD-derived links with integer `solid` indices")
    assigned = {}
    for link in links:
        index = int(link["solid"])
        if index < 0 or index >= len(solids):
            raise ValueError(f"link {link['name']}: solid index {index} outside STEP solid range 0..{len(solids)-1}")
        if index in assigned:
            raise ValueError(f"STEP solid {index} is mapped by both {assigned[index]} and {link['name']}")
        assigned[index] = link["name"]
    if len(assigned) != len(solids):
        missing = sorted(set(range(len(solids))) - set(assigned))
        raise ValueError(f"robot.json must map every STEP solid; unmapped solid indices: {missing}")
    out = []
    for i, solid in enumerate(solids):
        try:
            verts, faces = solid.tessellate(0.35)
        except Exception as e:
            raise RuntimeError(f"could not tessellate STEP solid {i}: {e}") from e
        vv = np.asarray([[p.X, p.Y, p.Z] for p in verts], float)
        ff = np.asarray(faces, int)
        if vv.ndim != 2 or ff.ndim != 2 or ff.shape[1] != 3 or not len(ff):
            raise ValueError(f"STEP solid {i} has no triangle mesh")
        out.append({"solid": i, "link": assigned[i], "verts": vv, "faces": ff, "color": PALETTE[i % len(PALETTE)]})
    return out


def posed_vertices(mesh: dict, r: dict, q: dict, neutral: dict[str, np.ndarray]) -> np.ndarray:
    link = mesh["link"]
    if link not in neutral:
        raise ValueError(f"mapped CAD link {link!r} is missing from robot kinematic tree")
    F = rb.fk(r, q)["link"]
    M = F[link] @ neutral[link]
    M = M.copy()
    M[:3, 3] *= 1000.0  # robot FK uses metres; the STEP mesh uses millimetres
    return mesh["verts"] @ M[:3, :3].T + M[:3, 3]


def _bounds(meshes: list[dict], r: dict, qs: np.ndarray, names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    neutral = {n: np.linalg.inv(T) for n, T in rb.fk(r, {})["link"].items()}
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    # Sample every animation frame so no moving component is cropped.
    for row in qs:
        q = dict(zip(names, row.tolist()))
        for mesh in meshes:
            v = posed_vertices(mesh, r, q, neutral)
            lo = np.minimum(lo, v.min(0)); hi = np.maximum(hi, v.max(0))
    return lo, hi


def render(step: Path, robot_path: Path, trajectory: Path, out_gif: Path, max_frames: int = 48,
           title: str = "Humanoid arm") -> tuple[Path, Path, dict]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        from PIL import Image, ImageDraw
    except ImportError as e:
        raise RuntimeError("matplotlib and Pillow are required for GIF rendering") from e
    r = json.loads(robot_path.read_text())
    rb.validate(r)
    names = [j["name"] for j in rb._movable(r)]
    times, qs = read_trajectory(trajectory, names, max_frames)
    meshes = load_meshes(step, r)
    neutral = {n: np.linalg.inv(T) for n, T in rb.fk(r, {})["link"].items()}
    lo, hi = _bounds(meshes, r, qs, names)
    center, span = (lo + hi) / 2, max(float(np.max(hi - lo)), 1.0)
    half = span * 0.58
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    rendered: list[Image.Image] = []
    for time_s, row in zip(times, qs):
        q = dict(zip(names, row.tolist()))
        fig = plt.figure(figsize=(7.2, 5.4), dpi=105, facecolor="#f4f6f9")
        ax = fig.add_subplot(111, projection="3d", facecolor="#f4f6f9")
        for mesh in meshes:
            v = posed_vertices(mesh, r, q, neutral)
            poly = Poly3DCollection(v[mesh["faces"]], facecolors=mesh["color"], edgecolors=(0.08, 0.12, 0.18, 0.16),
                                    linewidths=0.14, antialiased=True)
            ax.add_collection3d(poly)
        ax.set_xlim(center[0] - half, center[0] + half)
        ax.set_ylim(center[1] - half, center[1] + half)
        ax.set_zlim(center[2] - half, center[2] + half)
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=22, azim=-55)
        ax.set_xlabel("X mm"); ax.set_ylabel("Y mm"); ax.set_zlabel("Z mm")
        ax.set_title(f"{title} · t = {time_s:.2f} s", color="#172638", pad=14)
        ax.grid(True, color="#c7d0d9", linewidth=0.5, alpha=0.6)
        fig.tight_layout()
        fig.canvas.draw()
        img = Image.fromarray(np.asarray(fig.canvas.buffer_rgba())[..., :3].copy(), mode="RGB")
        plt.close(fig)
        rendered.append(img)
    # Duration is based on the CSV timestamps and keeps the GIF rate close to real time.
    frame_ms = max(20, int(round((times[-1] - times[0]) * 1000 / max(1, len(times) - 1))))
    rendered[0].save(out_gif, save_all=True, append_images=rendered[1:], duration=frame_ms, loop=0, optimize=True)

    # A small, shareable still contact sheet with the trajectory's start/mid/end poses.
    picks = sorted(set([0, len(rendered) // 4, len(rendered) // 2, (3 * len(rendered)) // 4, len(rendered) - 1]))
    thumb_w, thumb_h = 420, 330
    sheet = Image.new("RGB", (thumb_w * len(picks), thumb_h + 32), "#f4f6f9")
    draw = ImageDraw.Draw(sheet)
    for col, i in enumerate(picks):
        sheet.paste(rendered[i].resize((thumb_w, thumb_h)), (col * thumb_w, 0))
        draw.text((col * thumb_w + 12, thumb_h + 7), f"t = {times[i]:.2f} s", fill="#172638")
    contact = out_gif.with_name(out_gif.stem + "_contact.png")
    sheet.save(contact)
    summary = {"title": title, "frames": len(rendered), "duration_s": float(times[-1] - times[0]), "step_solids": len(meshes),
               "joint_order": names, "gif": str(out_gif), "contact_sheet": str(contact),
               "note": "Rigid-link rendering of an offline trajectory; no physics, collision verdict, or hardware control is implied."}
    return out_gif, contact, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--step", type=Path, required=True, help="neutral-pose CAD assembly STEP")
    ap.add_argument("--robot", type=Path, required=True, help="Oresme robot JSON with solid indices")
    ap.add_argument("--trajectory", type=Path, required=True, help="CSV produced by plan_motion.py")
    ap.add_argument("--out", type=Path, default=Path("humanoid_motion.gif"), help="output GIF path")
    ap.add_argument("--frames", type=int, default=48, help="maximum rendered frames")
    ap.add_argument("--title", default="Humanoid arm", help="figure title")
    args = ap.parse_args(argv)
    try:
        if args.frames < 2:
            raise ValueError("--frames must be at least 2")
        gif, contact, summary = render(args.step, args.robot, args.trajectory, args.out, args.frames, args.title)
        summary_path = gif.with_name(gif.stem + "_render.json")
        summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    except (ValueError, KeyError, OSError, RuntimeError) as e:
        ap.error(str(e))
    print(f"Rendered {summary['frames']} frames ({summary['duration_s']:.2f} s)\nGIF: {gif}\nContact sheet: {contact}\nSummary: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
