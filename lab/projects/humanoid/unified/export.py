"""Exports of the mate-solved unified assembly: STEP, GLB, URDF (+meshes), MJCF, BOM, mass properties, mate report."""
from __future__ import annotations

import csv
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from build123d import Compound, export_gltf, export_step

import props as PR


def _f(v):
    return " ".join(f"{float(x):.9g}" for x in np.atleast_1d(v))


def write_urdf(U, H, out):
    out = Path(out)
    (out / "meshes").mkdir(parents=True, exist_ok=True)
    for p in (H.work / "meshes").glob("*.stl"):
        shutil.copy(p, out / "meshes" / p.name)
    root = ET.Element("robot", name="oresme_humanoid_unified")
    sole = U["meta"]["sole"]
    for ln, L in U["links"].items():
        el = ET.SubElement(root, "link", name=ln)
        ine = ET.SubElement(el, "inertial")
        ET.SubElement(ine, "origin", xyz=_f(L["com"]), rpy="0 0 0")
        ET.SubElement(ine, "mass", value=_f(L["mass"]))
        I = L["I"]
        ET.SubElement(ine, "inertia", ixx=_f(I[0, 0]), iyy=_f(I[1, 1]), izz=_f(I[2, 2]), ixy=_f(I[0, 1]), ixz=_f(I[0, 2]), iyz=_f(I[1, 2]))
        g = ET.SubElement(ET.SubElement(el, "visual"), "geometry")
        ET.SubElement(g, "mesh", filename=f"meshes/{ln}.stl", scale="0.001 0.001 0.001")
        if ln.endswith("foot"):
            col = ET.SubElement(el, "collision")
            ET.SubElement(col, "origin", xyz=_f(np.array(sole["centre"]) / 1000), rpy="0 0 0")
            ET.SubElement(ET.SubElement(col, "geometry"), "box", size=_f(np.array(sole["size"]) / 1000))
    for j in U["robot"]["joints"]:
        el = ET.SubElement(root, "joint", name=j["name"], type="revolute")
        ET.SubElement(el, "parent", link=j["parent"]); ET.SubElement(el, "child", link=j["child"])
        ET.SubElement(el, "origin", xyz=_f(np.array(j["origin_xyz_mm"]) / 1000), rpy="0 0 0")
        ET.SubElement(el, "axis", xyz=_f(j["axis"]))
        a = PR.ACT_DB[j["motor"]]
        ET.SubElement(el, "limit", lower=_f(np.radians(j["lower"])), upper=_f(np.radians(j["upper"])), effort=_f(a["stall_torque_nm"]),
                      velocity=_f(a["no_load_rpm"] * 2 * np.pi / 60))
        ET.SubElement(el, "dynamics", damping="0.02", friction="0.03")
    ET.indent(root)
    p = out / "humanoid_unified.urdf"
    p.write_text('<?xml version="1.0"?>\n' + ET.tostring(root, encoding="unicode") + "\n")
    return p


def write_mjcf(H, out):
    out = Path(out)
    (out / "meshes").mkdir(parents=True, exist_ok=True)
    for p in (H.work / "meshes").glob("*.stl"):
        shutil.copy(p, out / "meshes" / p.name)
    xml = H.xml.replace(str(H.work / "meshes"), "meshes")
    p = out / "humanoid_unified_mujoco.xml"
    p.write_text(xml)
    return p


def write_cad(U, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    comp = Compound(children=[U["shapes"][k] for k in U["shapes"]], label="humanoid_unified")
    export_step(comp, str(out / "humanoid_unified.step"))
    export_gltf(comp, str(out / "humanoid_unified.glb"), binary=True)
    return out / "humanoid_unified.step", out / "humanoid_unified.glb"


def write_bom_and_mass(U, out):
    out = Path(out)
    rows = []
    for k, p in U["parts"].items():
        rows.append(dict(part=k, link=p["link"], material=p["material"], density_g_cm3=round(p["density"], 4), volume_cm3=round(p["vol_mm3"] / 1000, 3),
                         mass_g=round(p["mass"] * 1000, 2), com_x_mm=round(p["com"][0], 2), com_y_mm=round(p["com"][1], 2), com_z_mm=round(p["com"][2], 2)))
    with (out / "BOM_mass.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    mp = dict(total_mass_kg=U["mass"], com_m_pelvis_frame=[float(x) for x in U["com"]],
              links={ln: dict(mass_kg=L["mass"], com_local_m=[float(x) for x in L["com"]], inertia_about_com_kgm2=np.asarray(L["I"]).tolist(), origin_mm=[float(x) for x in L["origin"]], parts=L["parts"])
                     for ln, L in U["links"].items()},
              assumptions=["structure = PETG 1.27 g/cm3, 100 % solid walls as modelled (real prints with infill are lighter)",
                           "actuators = envelope boxes whose density is set so mass = datasheet mass (mass distribution inside is uniform: an approximation)",
                           "battery / controller / head electronics = lumped boxes with assumed masses (190 / 120 / 70 g); no wiring, fasteners, bearings or connectors"])
    (out / "mass_properties.json").write_text(json.dumps(mp, indent=1))
    return rows
