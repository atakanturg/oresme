"""Motion animation of a declared mechanism (pyvista off-screen; run as a script so a VTK crash cannot take the caller down):
python _motion_anim.py model.step mech.json out.gif [lo hi [frames]]  -> sweeps the drive joint lo..hi..lo (default: declared range, clipped
to where the mechanism closes) and writes an animated GIF plus a PNG strip next to it."""
import json
import sys
from pathlib import Path

import numpy as np

from oresme.tools import mechanism as mc


def frames(step, mech, lo=None, hi=None, n=14):
    m = mech
    drive = m["drive"]["joint"]
    r = mc.lim(m, drive)
    explicit = lo is not None and hi is not None
    lo, hi = (r[0] if lo is None else lo), (r[1] if hi is None else hi)
    if hi - lo > 360 and not explicit:
        hi = lo + 360
    vals = [lo + (hi - lo) * i / n for i in range(n + 1)]
    qs = mc.track(m, vals, step=2.0)
    good = [(v, q) for v, q in zip(vals, qs) if q is not None]
    return good + good[-2:0:-1]


def render(step, mech, out_gif, lo=None, hi=None, n=14):
    import pyvista as pv
    from PIL import Image
    pv.OFF_SCREEN = True
    links = mc.load_links(step)
    meshes = {}
    for lab, ss in links.items():
        vs, fs = [], []
        for s in ss:
            v, t = s.tessellate(0.2)
            base = sum(len(x) for x in vs)
            vs.append(np.array([[p.X, p.Y, p.Z] for p in v])); fs.append(np.array(t) + base)
        pts, tri = np.vstack(vs), np.vstack(fs)
        meshes[lab] = (pts, np.hstack([np.full((len(tri), 1), 3), tri]).ravel())
    fr = frames(step, mech, lo, hi, n)
    allpts = np.vstack([p for p, _ in meshes.values()])
    lo_, hi_ = allpts.min(0), allpts.max(0)
    for _v, q in fr:      # union bounding box over the whole sweep so no frame leaves the view
        T = mc.poses(mech, q)
        for lab, (pts, _f) in meshes.items():
            Tl = T[mc.link_of(mech, lab)]
            w = pts[::7] @ Tl[:3, :3].T + Tl[:3, 3]
            lo_, hi_ = np.minimum(lo_, w.min(0)), np.maximum(hi_, w.max(0))
    c = (lo_ + hi_) / 2
    L = float(np.linalg.norm(hi_ - lo_)) * 1.25
    from oresme.tools.scene import PALETTE
    palette = PALETTE
    try:    # colours consistent with the stills (materials.json beside the design, if exported next to it)
        from oresme.tools.scene import load_scene
        mj = Path(step).parent / "materials.json"
        cmap = {p["name"]: p["color"] for p in load_scene(Path(step), mj if mj.exists() else None)}
    except Exception:
        cmap = {}
    imgs = []
    pl = pv.Plotter(off_screen=True, window_size=(640, 480))
    pl.set_background("#f4f6f9", top="#aab7c8")
    for _v, q in fr:
        pl.clear()
        T = mc.poses(mech, q)
        for i, (lab, (pts, faces)) in enumerate(sorted(meshes.items())):
            Tl = T[mc.link_of(mech, lab)]
            pl.add_mesh(pv.PolyData(pts @ Tl[:3, :3].T + Tl[:3, 3], faces), color=cmap.get(lab, palette[i % len(palette)]), smooth_shading=True, specular=0.4, specular_power=20)
        pl.camera_position = [(c[0] + 0.7 * L, c[1] - 0.9 * L, c[2] + 0.7 * L), tuple(c), (0, 0, 1)]
        imgs.append(Image.fromarray(pl.screenshot(return_img=True)))
    pl.close()
    imgs[0].save(out_gif, save_all=True, append_images=imgs[1:], duration=90, loop=0)
    k = max(1, len(fr) // 2 // 5)
    sel = imgs[: len(fr) // 2 + 1 : k][:6]
    strip = Image.new("RGB", (sum(i.width for i in sel), sel[0].height), "white")
    x = 0
    for i in sel:
        strip.paste(i, (x, 0)); x += i.width
    strip.save(Path(out_gif).with_name("motion_strip.png"))
    return len(imgs)


if __name__ == "__main__":
    a = sys.argv
    links = mc.load_links(a[1])
    mech = mc.validate_mech(json.loads(Path(a[2]).read_text()), list(links))
    print(render(a[1], mech, a[3], *(float(x) for x in a[4:6]), n=int(a[6]) if len(a) > 6 else 14))
