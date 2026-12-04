"""Headless, orthographic STL previews when VTK/OpenGL rendering is unavailable.

This is a viewing aid, not a section analysis or a geometric measurement.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import trimesh


def render(stl: Path, prefix: Path, views: tuple[str, ...] = ("iso", "side", "cut")) -> list[Path]:
    mesh = trimesh.load_mesh(stl, force="mesh", process=False)
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError("STL has no triangles")
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=int)
    # Keep large assemblies responsive. Sampling affects only this preview.
    faces = faces[::max(1, int(np.ceil(len(faces) / 12000)))]
    center = (vertices.min(axis=0) + vertices.max(axis=0)) / 2
    vertices -= center
    written = []
    for view in views:
        direction = np.array((0.9, -1.1, 0.65) if view != "side" else (0.05, -1.0, 0.15), dtype=float)
        direction /= np.linalg.norm(direction)
        right = np.cross((0, 0, 1), direction)
        right /= np.linalg.norm(right)
        up = np.cross(direction, right)
        xy = np.column_stack((vertices @ right, vertices @ up))
        span = np.ptp(xy, axis=0)
        scale = min(900 / max(span[0], 1e-9), 620 / max(span[1], 1e-9))
        xy = xy * scale + (500, 350)
        if view == "cut":
            # Approximate cutaway by showing only faces on the camera side of
            # the central plane. Exact section geometry remains in STEP.
            keep = (vertices[faces].mean(axis=1) @ direction) >= 0
            shown = faces[keep]
        else:
            shown = faces
        depths = vertices[shown].mean(axis=1) @ direction
        order = np.argsort(depths)
        image = Image.new("RGB", (1000, 700), "#f4f6f9")
        draw = ImageDraw.Draw(image)
        light = np.array((0.35, -0.4, 0.85)); light /= np.linalg.norm(light)
        for index in order:
            tri = shown[index]
            points = [tuple(map(float, xy[i])) for i in tri]
            edge1, edge2 = vertices[tri[1]] - vertices[tri[0]], vertices[tri[2]] - vertices[tri[0]]
            normal = np.cross(edge1, edge2)
            normal /= max(np.linalg.norm(normal), 1e-12)
            shade = 0.55 + 0.35 * abs(float(normal @ light))
            color = tuple(int(c * shade) for c in (125, 161, 203))
            draw.polygon(points, fill=color, outline="#3e5369")
        target = prefix.with_name(f"{prefix.name}_{view}.png")
        image.save(target)
        written.append(target)
    return written


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]), tuple(sys.argv[3].split(",")) if len(sys.argv) > 3 else ("iso", "side", "cut"))
