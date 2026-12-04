"""Off-screen studio renders (pyvista/VTK) of a design: per-part colour + metal/plastic/rubber finish, gradient backdrop, ground
plane with soft contact shadow, edge lines. Views: iso (hero), side (front, orthographic), cut (cutaway), exploded (assemblies).
Runs as a script so a VTK crash can never take the caller down:
    python preview.py model.stl out_prefix [model.step [materials.json]]   -> out_prefix_{iso,side,cut,exploded}.png"""
import sys
from pathlib import Path

import numpy as np

W, H = 1600, 1100
EXPLODE = {}      # {part name: (dx, dy, dz)}, filled by render() from <step dir>/explode.json when present
# (ambient, diffuse, specular, specular_power) by finish
def _look(metallic, rough):
    if metallic > 0.5:
        return dict(ambient=0.18, diffuse=0.55, specular=0.9, specular_power=40)
    if rough > 0.7:
        return dict(ambient=0.3, diffuse=0.8, specular=0.05, specular_power=5)
    return dict(ambient=0.25, diffuse=0.75, specular=0.4, specular_power=22)


def _parts(stl, step, mats):
    import pyvista as pv
    if step and Path(step).exists():
        try:
            from oresme.tools.scene import load_scene
            ps = load_scene(Path(step), Path(mats) if mats else None)
            out = []
            for p in ps:
                f = np.hstack([np.full((len(p["tris"]), 1), 3), p["tris"]]).ravel()
                out.append((p, pv.PolyData(p["verts"], f)))
            if out:
                return out
        except Exception as e:
            sys.stderr.write(f"scene load failed, STL fallback: {e}\n")
    return [({"name": "model", "color": "#9db4d3", "metallic": 0.0, "roughness": 0.45}, pv.read(stl))]


def _shadow_tex(meshes, lo, hi, gx, gy, res=512):
    """Soft contact shadow: top-down silhouette of every part rasterised, blurred, as an RGBA ground texture."""
    import pyvista as pv
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.new("L", (res, res), 0)
    d = ImageDraw.Draw(img)
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    for _, m in meshes:
        pts, f = np.asarray(m.points), m.faces.reshape(-1, 4)[:, 1:]
        u = (pts[:, 0] - cx) / gx * res + res / 2
        v = res / 2 - (pts[:, 1] - cy) / gy * res
        for t in f:
            d.polygon([(u[i], v[i]) for i in t], fill=255)
    blur = max(res * 0.012, 4)
    a = np.asarray(img.filter(ImageFilter.GaussianBlur(blur * 2)), float) / 255
    a2 = np.asarray(img.filter(ImageFilter.GaussianBlur(blur * 0.6)), float) / 255
    a = np.clip(0.65 * a + 0.35 * a2, 0, 1)
    rgba = np.zeros((res, res, 4), np.uint8)
    rgba[..., :3] = (25, 32, 45)
    rgba[..., 3] = (a * 120).astype(np.uint8)
    # plane texture t axis runs +y upward; image rows run downward, so no flip is needed for v above
    return pv.Texture(rgba)


def _autocrop(f, margin=48, min_save=0.25):
    """Trim empty background (the gradient varies by row only) when it frees >= min_save of the frame; elongated parts (arms, forearms) otherwise render tiny."""
    try:
        from PIL import Image
        im = Image.open(f).convert("RGB")
        a = np.asarray(im).astype(int)
        d = np.abs(a - a[:, :1, :]).sum(2) > 24
        ys, xs = np.where(d)
        if not len(xs):
            return
        x0, x1, y0, y1 = max(xs.min() - margin, 0), min(xs.max() + margin, a.shape[1]), max(ys.min() - margin, 0), min(ys.max() + margin, a.shape[0])
        if (x1 - x0) * (y1 - y0) <= (1 - min_save) * a.shape[0] * a.shape[1]:
            im.crop((x0, y0, x1, y1)).save(f)
    except Exception:
        pass


def _scene(parts, view, prefix):
    import pyvista as pv
    pv.OFF_SCREEN = True
    allb = np.array([p.bounds for _, p in parts])
    lo, hi = allb[:, ::2].min(0), allb[:, 1::2].max(0)
    c, size = (lo + hi) / 2, float((hi - lo).max())
    meshes = [(i, p.copy()) for i, p in parts]
    if view == "exploded" and EXPLODE:      # optional: per-part vectors derived from the disassembly paths (Assembly.plan_assembly -> explode.json)
        for i, m in meshes:
            m.translate(EXPLODE.get(i.get("name"), (0, 0, 0)), inplace=True)
        lo = np.min([m.bounds[::2] for _, m in meshes], axis=0); hi = np.max([m.bounds[1::2] for _, m in meshes], axis=0)
        c, size = (lo + hi) / 2, float((hi - lo).max())
    elif view == "exploded":
        for i, m in meshes:
            d = np.array(m.center) - c
            m.translate(d / (np.linalg.norm(d) + 1e-9) * size * 0.2 if np.linalg.norm(d) > 1e-6 else (0, 0, 0), inplace=True)
        lo = np.min([m.bounds[::2] for _, m in meshes], axis=0); hi = np.max([m.bounds[1::2] for _, m in meshes], axis=0)
        c, size = (lo + hi) / 2, float((hi - lo).max())
    pl = pv.Plotter(off_screen=True, window_size=(W, H))
    pl.set_background("#f4f6f9", top="#aab7c8")
    pl.enable_anti_aliasing("ssaa")
    zfloor = lo[2] - 0.002 * size
    ext = hi - lo
    gx, gy = max(ext[0] * 1.6, size * 0.6), max(ext[1] * 1.6, size * 0.6)
    ground = pv.Plane(center=((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, zfloor), direction=(0, 0, 1), i_size=gx, j_size=gy)
    ground.texture_map_to_plane(origin=(((lo[0] + hi[0]) / 2) - gx / 2, ((lo[1] + hi[1]) / 2) - gy / 2, zfloor),
                                point_u=(((lo[0] + hi[0]) / 2) + gx / 2, ((lo[1] + hi[1]) / 2) - gy / 2, zfloor),
                                point_v=(((lo[0] + hi[0]) / 2) - gx / 2, ((lo[1] + hi[1]) / 2) + gy / 2, zfloor), inplace=True)
    pl.add_mesh(ground, texture=_shadow_tex(meshes, lo, hi, gx, gy), lighting=False)
    for k, (info, m) in enumerate(meshes):
        if view == "cut":
            m = m.clip(normal="z", origin=c, crinkle=False)
            if m.n_points == 0:
                continue
        edge_src = m.clean()
        m = m.compute_normals(split_vertices=True, feature_angle=35, auto_orient_normals=False) if m.n_cells else m
        look = _look(info["metallic"], info["roughness"])
        pl.add_mesh(m, color=info["color"], smooth_shading=True, **look)
        try:
            e = edge_src.extract_surface().extract_feature_edges(feature_angle=35, boundary_edges=True, non_manifold_edges=False)
            if e.n_cells:
                pl.add_mesh(e, color="#1c2430", line_width=1.5, opacity=0.6, lighting=False)
        except Exception:
            pass
    pl.remove_all_lights()
    L = size
    for pos, inten in (((0.9, -1.2, 1.6), 0.95), ((-1.4, -0.4, 0.9), 0.4), ((0.2, 1.5, 0.7), 0.35), ((0, 0, -1.0), 0.15)):
        li = pv.Light(position=tuple(c + np.array(pos) * L), focal_point=tuple(c), intensity=inten, light_type="scene light")
        pl.add_light(li)
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) - c
    asp = W / H
    tan = np.tan(np.radians(15))

    def cam(dirv, fit=0.9):
        dv = np.array(dirv, float); dv /= np.linalg.norm(dv)
        right = np.cross(dv, (0, 0, 1)); right /= np.linalg.norm(right)
        up = np.cross(right, dv)
        hx, hy, depth = np.abs(corners @ right).max(), np.abs(corners @ up).max(), (corners @ dv).max()
        dist = max(hy / (tan * fit), hx / (tan * asp * fit)) + depth
        return [tuple(c + dv * dist), tuple(c), (0, 0, 1)]
    if view == "front":
        pl.camera_position = [(c[0] + 3 * L, c[1], c[2] + 0.05 * L), tuple(c), (0, 0, 1)]
        pl.camera.enable_parallel_projection(); pl.camera.parallel_scale = 0.62 * max(ext[1], ext[2] * 1.45)
    elif view == "hero":      # closer 3/4 view from front-left, figure fills the frame
        pl.camera_position = cam((1.0, -0.8, 0.30), fit=0.95)
    elif view == "back":
        pl.camera_position = cam((-1.0, 0.9, 0.35), fit=0.95)
    elif view == "side":
        pl.camera_position = [(c[0], c[1] - 3 * L, c[2] + 0.1 * L), tuple(c), (0, 0, 1)]
        pl.camera.enable_parallel_projection(); pl.camera.parallel_scale = 0.62 * max(ext[0], ext[2] * 1.45)
    elif view == "cut":
        pl.camera_position = cam((0.55, -0.9, 1.0))
    else:
        pl.camera_position = cam((0.95, -1.25, 0.62))
    try:
        pl.enable_ssao(radius=size * 0.05, bias=size * 0.002, kernel_size=64)
    except Exception:
        pass
    f = f"{prefix}_{view}.png"
    pl.screenshot(f)
    pl.close()
    _autocrop(f)
    return f


def render(stl: str, prefix: str, step: str | None = None, mats: str | None = None, views: list[str] | None = None) -> list[str]:
    parts = _parts(stl, step, mats)
    EXPLODE.clear()
    try:
        ej = Path(step).with_name("explode.json") if step else None
        if ej is not None and ej.exists():
            import json
            EXPLODE.update({k: tuple(v) for k, v in json.loads(ej.read_text()).items()})
    except Exception:
        EXPLODE.clear()
    views = views or ["iso", "side", "cut"] + (["exploded"] if len(parts) > 1 else [])
    out = []
    for v in views:
        try:
            out.append(_scene(parts, v, prefix))
        except Exception as e:      # one failing view must not lose the others
            sys.stderr.write(f"view {v} failed: {type(e).__name__}: {e}\n")
    return out


if __name__ == "__main__":
    a = sys.argv
    print(render(a[1], a[2], a[3] if len(a) > 3 else None, a[4] if len(a) > 4 else None, a[5].split(",") if len(a) > 5 else None))
