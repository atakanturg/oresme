"""Runs in a separate process: builds the design script and writes every CAD interchange format.
Args: script_path out_dir basename [params_json] [fixtures_json]. Prints JSON {format: filename | {"error": ...}}."""
import json
import runpy
import sys
from pathlib import Path

script, out_dir, base = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
params = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
fixtures = json.loads(sys.argv[5]) if len(sys.argv) > 5 else []
FIX = {}
for fx in fixtures:        # harness-owned parts the design was built around; they are not exported as part of the design
    from build123d import Pos, import_step as _imp
    _s = Pos(*fx.get("pos", [0, 0, 0])) * _imp(fx["step"])
    _s.label = fx["name"]
    FIX[fx["name"]] = _s
from oresme.tools import assembly as A  # noqa: E402
_ns = runpy.run_path(script, init_globals={"P": params, "A": A, "FIXTURES": dict(FIX)})
shape = _ns.get("result")
out_dir.mkdir(parents=True, exist_ok=True)
res = {}
try:    # per-part material colours (sidecar written with the deliverable) so STEP carries names + colours for FreeCAD/Fusion
    mj = Path(script).with_name("materials.json")
    if mj.exists() and shape is not None:
        from build123d import Color
        from oresme.calc.materials import get_material
        spec_m = json.loads(mj.read_text())
        kids = list(getattr(shape, "children", []) or [])
        if len(kids) == len(list(shape.solids())):
            for k in kids:
                k.color = Color(get_material(spec_m["parts"].get(k.label) or spec_m["default"]).color)
except Exception as e:
    sys.stderr.write(f"part colours skipped: {e}\n")


def attempt(name, fn):
    try:
        f = out_dir / f"{base}.{name}"
        fn(f)
        res[name] = f.name if f.exists() and f.stat().st_size else {"error": "empty output"}
    except Exception as e:  # one failing format must not block the rest
        res[name] = {"error": f"{type(e).__name__}: {e}"[:200]}


from build123d import (Compound, ExportDXF, ExportSVG, Mesher, Plane, Unit, export_brep, export_gltf,  # noqa: E402
                       export_step, export_stl)

attempt("step", lambda f: export_step(shape, str(f)))
attempt("stl", lambda f: export_stl(shape, str(f)))
attempt("brep", lambda f: export_brep(shape, str(f)))
attempt("glb", lambda f: export_gltf(shape, str(f), binary=True))


def iges(f):
    from OCP.IGESControl import IGESControl_Writer
    w = IGESControl_Writer("MM", 0)
    w.AddShape(shape.wrapped)
    w.ComputeModel()
    if not w.Write(str(f)):
        raise RuntimeError("IGES write failed")


def threemf(f):
    m = Mesher()
    m.add_shape(shape, linear_deflection=0.05, angular_deflection=0.2)
    m.write(str(f))


def dxf_outline(f):
    """Plan view (XY silhouette + hidden edges) as 2-D DXF for laser/waterjet/CNC profiles."""
    d = ExportDXF(unit=Unit.MM)
    d.add_layer("outline")
    vis, _ = shape.project_to_viewport((0, 0, 100), viewport_up=(0, 1, 0))
    d.add_shape(Compound(vis), layer="outline")
    d.write(str(f))


def svg_iso(f):
    s = ExportSVG(unit=Unit.MM, scale=1)
    s.add_layer("v", line_weight=0.4)
    vis, hid = shape.project_to_viewport((100, -100, 80))
    s.add_shape(Compound(vis), layer="v")
    s.write(str(f))


attempt("iges", iges)
attempt("3mf", threemf)
attempt("dxf", dxf_outline)
attempt("svg", svg_iso)


try:    # declared mechanism -> mech.json beside the exports (drives motion.gif / mechanism.urdf)
    if _ns.get("MECH") is not None and shape is not None:
        from oresme.tools.mechanism import validate_mech
        _kids = list(getattr(shape, "children", []) or [])
        (out_dir / "mech.json").write_text(json.dumps(validate_mech(_ns["MECH"], [k.label or f"s{i}" for i, k in enumerate(_kids)])))
except Exception as e:
    res["mech.json"] = {"error": f"{type(e).__name__}: {e}"[:200]}


def bom_csv(f):
    """BOM.csv (part, qty, material, standard): from the Assembly builder if the script used one, else one row per labelled solid."""
    if A.REGISTRY:
        rows = A.REGISTRY[-1].bom()
    else:
        kids = list(getattr(shape, "children", []) or [])
        mj = Path(script).with_name("materials.json")
        mats = json.loads(mj.read_text()) if mj.exists() else {"default": "project default", "parts": {}}
        names = [k.label or f"s{i}" for i, k in enumerate(kids)] or [shape.label or "design"]
        rows = [{"part": n, "qty": 1, "material": mats["parts"].get(n, mats["default"]), "standard": "-"} for n in names]
        agg = {}
        for r in rows:
            agg.setdefault(r["part"], r)
        rows = list(agg.values())
    A.write_bom(rows, f)


def exploded(f):
    if not A.REGISTRY:
        raise RuntimeError("no Assembly in the script")
    export_step(A.REGISTRY[-1].exploded(), str(f))


def assembly_md(f):
    reg = A.REGISTRY[-1]
    if reg.plan is None:
        raise RuntimeError("no assembly plan (call asm.plan_assembly() in the script)")
    reg.write_assembly_md(f)
    if reg.explode_vectors:
        Path(f).with_name("explode.json").write_text(json.dumps(reg.explode_vectors))


for _name, _fn in (("BOM.csv", bom_csv), ("exploded.step", exploded), ("ASSEMBLY.md", assembly_md)):
    if _name == "ASSEMBLY.md" and (not A.REGISTRY or A.REGISTRY[-1].plan is None):
        continue
    if _name == "exploded.step" and not A.REGISTRY:
        continue
    try:
        _fn(out_dir / _name)
        res[_name] = _name
    except Exception as e:
        res[_name] = {"error": f"{type(e).__name__}: {e}"[:200]}
print(json.dumps(res))
