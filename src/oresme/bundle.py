"""Delivery bundle: the standard folder every finished project emits (layout + rules in docs/OUTPUTS.md).

`assemble` copies what a project actually produced into the layout, lists what is missing (never fabricating it) and writes
manifest.json (registry schema + file hashes) and README.md. `verify` re-checks hashes, validates the manifest with the registry
validator and rejects over-claims. A bundle directory is itself a valid registry design directory.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, registry

BUNDLE_SCHEMA = 1
DEFAULT_LICENSE = "CERN-OHL-P-2.0"   # hardware designs; see docs/DECISIONS.md
DIRS = ("cad", "print", "electronics", "firmware", "sim", "test_plan", "renders")
MAX_BYTES = 40_000_000       # larger files are omitted and listed, not silently dropped
BOM_COLS = ["part", "qty", "material", "standard", "source", "datasheet", "derating", "status"]
CLAIM_RE = re.compile(r"bench[- ]tested|field[- ]proven|physically (tested|validated)|experimentally validated|tested in hardware|validated on the bench", re.I)
NEG_RE = re.compile(r"\b(not|no|never|without|until|pending|requires?|needs?|unproven|nothing|neither|un\w+|<)\b|<", re.I)
TEMPLATE_MARK = "GENERATED TEMPLATE"


def harness_hash() -> str:
    h = hashlib.sha256()
    for p in sorted((Path(__file__).parent / "harness").glob("*.py")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Collector:
    def __init__(self, project: Path, out: Path):
        self.project, self.out = project, out
        self.roots = [project, project / "export", project / "deliverable", project / "print", project / "firmware"]
        self.omitted: list[dict] = []
        self.copied: set[str] = set()

    def find(self, *names: str) -> list[Path]:
        seen, hits = set(), []
        for r in self.roots:
            for n in names:
                for p in sorted(r.glob(n)):
                    if p.is_file() and p.resolve() not in seen:
                        seen.add(p.resolve()); hits.append(p)
        return hits

    def put(self, src: Path, dest: str) -> bool:
        if src.stat().st_size > MAX_BYTES:
            self.omitted.append({"path": dest, "reason": f"larger than {MAX_BYTES // 10**6} MB ({src.stat().st_size // 10**6} MB); regenerate from the project"})
            return False
        d = self.out / dest
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, d)
        self.copied.add(dest)
        return True


def _bom(col: _Collector, discipline: str) -> list[dict]:
    srcs = col.find("BOM.csv")
    if not srcs:
        return []
    rows = list(csv.DictReader(srcs[0].open()))
    out = []
    for r in rows:
        r = {k: (v or "") for k, v in r.items() if k}
        r.setdefault("source", ""); r.setdefault("datasheet", ""); r.setdefault("derating", "")
        # a row is only VERIFIED if the source file already carried both a source and a datasheet; we never invent either
        r["status"] = "VERIFIED" if (r["source"] and r["datasheet"] and r.get("status", "").upper() == "VERIFIED") else "UNVERIFIED"
        r["source"] = r["source"] or "UNSOURCED"
        r["derating"] = r["derating"] or ("not checked" if discipline == "electronics" else "n/a")
        out.append(r)
    return out


def _parse_report(report: Path | None) -> dict:
    if not report or not report.exists():
        return {"verified": None, "sim_pass": 0, "fail": 0, "pass_lines": []}
    t = report.read_text(errors="replace")
    lines = [l for l in t.splitlines() if re.match(r"\s*(PASS|FAIL)\b", l)]
    return {"verified": ("VERIFIED against" in t and "NOT VERIFIED" not in t),
            "sim_pass": sum(1 for l in lines if l.lstrip().startswith("PASS") and "[simulated" in l),
            "fail": sum(1 for l in lines if l.lstrip().startswith("FAIL")), "pass_lines": [l.strip() for l in lines if l.lstrip().startswith("PASS")]}


def _test_plan(discipline: str, title: str) -> str:
    mech = discipline == "mechanical"
    steps = (["Weigh the printed/machined assembly; compare with manifest mass (model value is CALCULATED from CAD density, not weighed).",
              "Dry-fit every part; check each fit and clearance against the CAD value with calipers/feeler gauges.",
              "Cycle every joint through its stated range by hand; record binding, play and range in degrees.",
              "Apply the stated load (start at 25 %, then 50/75/100 %) and measure deflection; stop at any crack or creep.",
              "Repeat the motion cycle 1000 times at rated speed; inspect wear, layer delamination, loosening."]
             if mech else
             ["Inspect the board/assembly against the netlist and BOM; check polarity of every diode, electrolytic and IC.",
              "Power from a current-limited bench supply (start 10 % of rated current limit, ramp voltage); measure quiescent current.",
              "Measure every key node voltage listed in the simulation report and record next to the simulated value.",
              "Sweep the load and temperature range stated in the requirements; log outputs and ripple with a scope.",
              "Check each component's voltage/current/power against its datasheet rating with a derating margin (BOM derating column)."])
    return (f"# TEST PLAN: {title}\n\n{TEMPLATE_MARK}: generic bench procedure for a {discipline} design, not derived from this design's analysis. "
            "Replace it with a project-specific plan before relying on it.\n\nNothing here has been executed. Passing these tests is what would move "
            "the evidence class to bench-tested; record results in test_plan/results/ (photos, CSV) and set built/measured in the manifest.\n\n"
            "## Procedure\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)) +
            "\n\n## Pass criteria\nState a numeric criterion per step before testing (e.g. mass within 5 % of the model, joint range within 3 deg, "
            "no node more than 10 % off simulation). Record: date, operator, equipment, calibration status, raw data.\n")


def assemble(project: Path, out: Path, *, id: str | None = None, title: str | None = None, author: str = "oresme-lab",
             license: str = DEFAULT_LICENSE, notes: list[str] | None = None, evidence_class: str | None = None) -> dict:
    project, out = Path(project).resolve(), Path(out)
    if not project.is_dir():
        raise FileNotFoundError(project)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty (bundles are never overwritten in place)")
    out.mkdir(parents=True, exist_ok=True)
    c = _Collector(project, out)
    missing: list[dict] = []
    miss = lambda part, why: missing.append({"part": part, "reason": why})   # noqa: E731

    has_cad = bool(c.find("model.step", "design.step", "*.step"))
    has_elec = bool(c.find("*.kicad_sch", "*.kicad_pcb"))
    discipline = "electronics" if has_elec and not has_cad else "mechanical" if has_cad and not has_elec else "mixed" if has_cad else "unknown"
    title = title or project.name
    id = id or re.sub(r"[^a-z0-9._-]+", "-", project.name.lower()).strip("-")[:63]

    # cad/
    for f in c.find("model.step", "design.step"):
        c.put(f, "cad/model.step"); break
    for f in c.find("exploded.step"):
        c.put(f, "cad/exploded.step")
    for f in c.find("model.stl"):
        c.put(f, "cad/model.stl"); break
    for f in c.find("model.3mf"):
        c.put(f, "cad/model.3mf"); break
    n3 = 0
    for f in c.find("parts/*.3mf"):
        n3 += c.put(f, f"cad/parts_3mf/{f.name}")
    for f in c.find("parts.json", "materials.json", "params.json", "checks.json"):
        c.put(f, f"cad/{f.name}")
    if has_cad:
        if not any(p.startswith("cad/model.stl") for p in c.copied):
            miss("cad/model.stl", "no STL in project outputs or omitted for size")
        if n3 == 0 and not (project / "export" / "parts").exists():
            miss("cad/parts_3mf/", "no per-part 3MF in project outputs")
    else:
        miss("cad/", "project has no CAD geometry")

    # print/
    pr = c.find("PRINT.md", "print.3mf", "print_oriented.stl", "model_multimaterial.3mf")
    for f in pr:
        c.put(f, f"print/{f.name}")
    ngc = len(c.find("parts/*.gcode"))
    if ngc:
        c.omitted.append({"path": "print/gcode", "reason": f"{ngc} per-part gcode files not bundled (regenerable with `oresme print`); PRINT.md has the slicer summary"})
    if has_cad and not any(p.startswith("print/") for p in c.copied):
        miss("print/", "no print analysis or slicer output (PRINT.md / print.3mf)")
    elif has_cad and not (project / "export" / "PRINT.md").exists() and not (project / "PRINT.md").exists():
        miss("print/PRINT.md", "no print report; orientation/support/material not documented")
    if not has_cad:
        miss("print/", "not a printable mechanical project")

    # electronics/
    for f in c.find("*.kicad_sch", "*.kicad_pcb", "*.kicad_pro", "*.net", "*netlist*.xml", "*netlist*.cir", "design.json", "*.drl", "*.pdf"):
        c.put(f, f"electronics/{f.name}")
    for f in c.find("svg/*.svg"):
        c.put(f, f"electronics/{f.name}")
    for gd in [project / "gerbers", project / "export" / "gerbers"]:
        if gd.is_dir():
            for g in sorted(gd.iterdir()):
                c.put(g, f"electronics/gerbers/{g.name}")
    if has_elec:
        for pat, what in (("*.kicad_pcb", "KiCad PCB layout"), ("*.kicad_pro", "KiCad project file")):
            if not c.find(pat):
                miss("electronics/" + pat.replace("*", "design"), f"{what} not produced")
        if not any(p.startswith("electronics/gerbers/") for p in c.copied):
            miss("electronics/gerbers/", "no gerbers (no PCB layout was produced)")
    else:
        miss("electronics/", "project has no electronics")

    # firmware/
    fw = [p for p in (project / "firmware").rglob("*") if p.is_file()] if (project / "firmware").is_dir() else []
    for f in c.find("*.ino", "platformio.ini") + fw:
        c.put(f, f"firmware/{f.relative_to(project / 'firmware').as_posix() if (project / 'firmware') in f.parents else f.name}")
    if not any(p.startswith("firmware/") for p in c.copied):
        miss("firmware/", "no firmware in project")

    # sim/
    rep = (c.find("REPORT.md") or [None])[0]
    if rep:
        c.put(rep, "sim/REPORT.md")
    for f in c.find("motion*.gif", "motion_strip.png", "mech*.json", "mechanism.urdf", "ranges.json", "tendon.json", "poses.json"):
        c.put(f, f"sim/{f.name}")
    for sd in sorted(project.glob("sim*/*_OUT")) + sorted(project.glob("sim*/*/*_OUT")):
        for f in sorted(sd.glob("*")):
            if f.is_file():
                c.put(f, f"sim/{sd.parent.name}/{sd.name}/{f.name}")
    if not any(p.startswith("sim/") for p in c.copied):
        miss("sim/", "no simulation outputs")
    elif not rep:
        miss("sim/REPORT.md", "no harness delivery report; only raw sim outputs/checks present")

    # renders/
    for f in c.find("preview_*.png", "model.glb", "motion_strip.png"):
        c.put(f, f"renders/{f.name}")
    sheet = [out / "renders" / n for n in ("preview_iso.png", "preview_side.png", "preview_cut.png", "preview_exploded.png", "motion_strip.png") if (out / "renders" / n).exists()]
    try:
        from PIL import Image
        if sheet:
            ims = [Image.open(p).convert("RGB") for p in sheet][:4]
            w = 640; ims = [i.resize((w, max(1, int(i.height * w / i.width)))) for i in ims]
            hh = max(i.height for i in ims); cols = 2; rows = (len(ims) + 1) // 2
            cs = Image.new("RGB", (w * cols, hh * rows), "white")
            for k, im in enumerate(ims):
                cs.paste(im, ((k % cols) * w, (k // cols) * hh))
            cs.save(out / "renders" / "contact_sheet.png"); c.copied.add("renders/contact_sheet.png")
    except Exception as e:   # noqa: BLE001
        miss("renders/contact_sheet.png", f"not generated: {type(e).__name__}")
    if not sheet:
        miss("renders/contact_sheet.png", "no preview renders in project outputs")
    if not (out / "renders" / "model.glb").exists():
        miss("renders/model.glb", "no GLB in project outputs or omitted for size")

    # test_plan/
    tp = c.find("TEST_PLAN.md")
    generated = not tp
    if tp:
        c.put(tp[0], "test_plan/TEST_PLAN.md")
    else:
        (out / "test_plan").mkdir(exist_ok=True)
        (out / "test_plan" / "TEST_PLAN.md").write_text(_test_plan(discipline, title)); c.copied.add("test_plan/TEST_PLAN.md")
        miss("test_plan/TEST_PLAN.md (project-specific)", "project has none; a generic template was generated and is labelled as such")

    # BOM.csv
    bom = _bom(c, discipline)
    if bom:
        cols = BOM_COLS + [k for k in bom[0] if k not in BOM_COLS]
        with (out / "BOM.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader()
            for r in bom:
                w.writerow({k: r.get(k, "") for k in cols})
    else:
        miss("BOM.csv", "no bill of materials in project outputs")
    unver = sum(1 for r in bom if r["status"] != "VERIFIED")

    # evidence
    rp = _parse_report(rep)
    gates, proven = [], []
    geom_ok = False
    chk = project / "export" / "checks.json"
    chk = chk if chk.exists() else project / "checks.json"
    if chk.exists():
        try:
            geom_ok = bool(json.loads(chk.read_text()).get("valid"))
        except Exception:   # noqa: BLE001
            pass
    built_ok = bool(c.find("parts.json")) and (out / "cad" / "model.step").exists()
    if has_cad and (geom_ok or rp["verified"]):
        gates.append("geometry"); proven.append({"claim": "CAD model builds and passes the harness validity/interference checks", "class": "modelled"})
    elif has_cad and built_ok:
        gates.append("geometry"); proven.append({"claim": "CAD assembly builds as valid solids with per-part mass (parts.json); no recorded interference/validity report in the bundle", "class": "modelled"})
    elif has_cad and (out / "cad" / "model.step").exists():
        proven.append({"claim": "CAD geometry exists (no passing validity report found)", "class": "concept"})
    if has_elec and rp["verified"]:
        gates.append("geometry"); proven.append({"claim": "ERC clean and simulated netlist equals KiCad netlist", "class": "modelled"})
    if rp["verified"] and rp["sim_pass"] and not rp["fail"]:
        gates.append("simulation"); proven.append({"claim": f"{rp['sim_pass']} requirement(s) pass in SPICE/solver simulation (model values, not measurements)", "class": "simulated"})
    gates = sorted(set(gates), key=gates.index)
    auto = "simulated" if "simulation" in gates else "modelled" if "geometry" in gates else "concept"
    ec = evidence_class or auto
    unproven = ["No physical prototype has been built (built=false)", "No bench measurement exists (measured=false)",
                "Safety, regulatory and certification status not assessed"]
    if unver:
        unproven.append(f"{unver} BOM line(s) UNVERIFIED: no sourcing or datasheet confirmation")
    if discipline in ("mechanical", "mixed"):
        unproven += ["Strength, fatigue, creep and wear of printed/machined parts not tested", "Actuator torque/speed margins rest on catalogue or assumed values"]
    if discipline in ("electronics", "mixed"):
        unproven += ["Component derating against datasheets not checked", "EMC, thermal behaviour and tolerance beyond simulated corners not measured"]
    if generated:
        unproven.append("Test plan is a generic template, not derived from this design")
    unproven += notes or []

    manifest = {"schema": registry.SCHEMA_VERSION, "bundle_schema": BUNDLE_SCHEMA, "id": id, "title": title, "author": author, "license": license,
                "evidence_class": ec, "harness_version": __version__, "harness_hash": harness_hash(), "gates_passed": gates,
                "unproven": unproven, "built": False, "measured": False, "discipline": discipline, "proven": proven, "missing": missing,
                "omitted": c.omitted, "test_plan_generated": generated, "bom_lines": len(bom), "bom_unverified": unver,
                "third_party": [], "source_project": project.name, "created": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "files": {}}
    (out / "README.md").write_text(_readme(manifest, out))
    (out / "LICENSE.md").write_text(_license(manifest))
    c.copied |= {"README.md", "LICENSE.md"}
    finalize(out, manifest)
    return manifest


def finalize(out: Path, manifest: dict) -> None:
    """(Re)hash every file except manifest.json and write the manifest."""
    manifest["files"] = {p.relative_to(out).as_posix(): {"sha256": sha256(p), "bytes": p.stat().st_size}
                         for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")


def _license(m: dict) -> str:
    lic = m["license"]
    return (f"# License and provenance\n\nDeclared license of this design: **{lic}**."
            + (" (NOASSERTION: the owner has not chosen a license; nothing here is licensed for reuse until they do.)" if lic == "NOASSERTION" else "") +
            "\n\n## Third-party references\n" + ("".join(f"- {t}\n" for t in m["third_party"]) or
            "None recorded. Standard-part geometry and catalogue values come from Oresme's data packs, which cite their own sources; "
            "no third-party datasheets, CAD models or KiCad demo files are redistributed in this bundle.\n") +
            "\n## Tooling\nGenerated by Oresme " + m["harness_version"] + f" (harness {m['harness_hash']}). KiCad, ngspice, PrusaSlicer and FreeCAD were invoked as external programs; their output files carry no extra license from them.\n")


def _readme(m: dict, out: Path) -> str:
    ladder = " < ".join(registry.EVIDENCE)
    present = {d: (out / d).is_dir() and any((out / d).rglob("*.*")) for d in DIRS}
    miss = "\n".join(f"- **{x['part']}**: {x['reason']}" for x in m["missing"]) or "- (nothing missing)"
    return (f"# {m['title']}\n\n"
            f"Delivery bundle `{m['id']}` ({m['discipline']}), generated from project `{m['source_project']}` on {m['created']} by Oresme {m['harness_version']} "
            f"(harness {m['harness_hash']}). Run `oresme bundle verify .` to check file hashes and claims.\n\n"
            f"## Evidence class: {m['evidence_class']}\n\nLadder: {ladder}. Gates passed: {', '.join(m['gates_passed']) or 'none'}. "
            f"Built: {m['built']}. Measured: {m['measured']}.\n\n"
            "## Proven (software evidence only)\n" + ("\n".join(f"- [{p['class']}] {p['claim']}" for p in m["proven"]) or "- Nothing beyond the existence of files.") +
            "\n\n## NOT proven\n" + "\n".join(f"- {u}" for u in m["unproven"]) +
            "\n\n## Contents\n" + "\n".join(f"- `{d}/`: {'present' if present[d] else 'MISSING'}" for d in DIRS) +
            f"\n- `BOM.csv`: {'present (' + str(m['bom_lines']) + ' lines, ' + str(m['bom_unverified']) + ' UNVERIFIED)' if m['bom_lines'] else 'MISSING'}\n"
            "- `manifest.json`, `LICENSE.md`\n\n## Missing or omitted (listed honestly, never faked)\n" + miss +
            ("\n" + "\n".join(f"- omitted {o['path']}: {o['reason']}" for o in m["omitted"]) if m["omitted"] else "") + "\n")


def verify(d: Path) -> list[str]:
    """Problems with a bundle (empty = ok): hashes, manifest schema, honesty of missing list, over-claims."""
    d = Path(d)
    mf = d / "manifest.json"
    if not mf.exists():
        return ["manifest.json missing"]
    try:
        m = json.loads(mf.read_text())
    except json.JSONDecodeError as e:
        return [f"manifest.json invalid JSON: {e}"]
    errs = [f"manifest: {e}" for e in registry.validate(m)]
    if not isinstance(m, dict) or errs and not isinstance(m.get("files"), dict):
        return errs
    if m.get("bundle_schema") != BUNDLE_SCHEMA:
        errs.append(f"bundle_schema must be {BUNDLE_SCHEMA}")
    files = m.get("files") or {}
    actual = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and p.name != "manifest.json"}
    for rel, info in files.items():
        p = d / rel
        if not p.is_file():
            errs.append(f"listed file missing: {rel}")
        elif sha256(p) != info.get("sha256"):
            errs.append(f"hash mismatch: {rel}")
    for rel in sorted(actual - set(files)):
        errs.append(f"unlisted file (not in manifest): {rel}")
    names = [x.get("part", "") for x in m.get("missing", [])]
    for need in ("README.md", "LICENSE.md"):
        if need not in files:
            errs.append(f"required file absent: {need}")
    for dd in DIRS:
        if not any(k.startswith(dd + "/") for k in files) and not any(n.startswith(dd + "/") for n in names):
            errs.append(f"{dd}/ is empty but not listed under missing")
    if "BOM.csv" not in files and "BOM.csv" not in names:
        errs.append("BOM.csv absent but not listed under missing")
    for n in names:                       # a 'missing' entry that exists is a contradiction
        if n in files:
            errs.append(f"listed as missing but present: {n}")
    # over-claims
    ec = m.get("evidence_class")
    if ec in registry.EVIDENCE and registry.EVIDENCE.index(ec) >= 3:
        if not any(k.startswith("test_plan/results") or k.startswith("test_plan/report") for k in files):
            errs.append(f"evidence_class '{ec}' needs test results under test_plan/results/ or test_plan/report*")
    elif m.get("built") or m.get("measured"):
        errs.append("built/measured true without bench-tested evidence class")
    rd = d / "README.md"
    if rd.exists() and ec in registry.EVIDENCE and registry.EVIDENCE.index(ec) < 3:
        for i, line in enumerate(rd.read_text().splitlines(), 1):
            if CLAIM_RE.search(line) and not NEG_RE.search(line):
                errs.append(f"README.md:{i} makes a bench/field claim unsupported by evidence_class '{ec}': {line.strip()[:80]}")
    tpf = d / "test_plan" / "TEST_PLAN.md"
    if tpf.exists() and TEMPLATE_MARK in tpf.read_text() and not m.get("test_plan_generated"):
        errs.append("TEST_PLAN.md is a generated template but manifest.test_plan_generated is false")
    bom = d / "BOM.csv"
    if bom.exists():
        for i, r in enumerate(csv.DictReader(bom.open()), 2):
            if r.get("status") not in ("VERIFIED", "UNVERIFIED"):
                errs.append(f"BOM.csv:{i} status must be VERIFIED or UNVERIFIED")
            elif r["status"] == "VERIFIED" and (not r.get("source") or r["source"] == "UNSOURCED" or not r.get("datasheet")):
                errs.append(f"BOM.csv:{i} VERIFIED without source and datasheet")
    return errs


def main(argv: list[str]) -> int:
    """oresme bundle PROJECT_DIR --out DIR | oresme bundle verify DIR"""
    import argparse
    if argv[:1] == ["verify"]:
        ap = argparse.ArgumentParser(prog="oresme bundle verify"); ap.add_argument("dir", type=Path)
        a = ap.parse_args(argv[1:])
        errs = verify(a.dir)
        for e in errs:
            print("FAIL", e)
        print("bundle OK" if not errs else f"{len(errs)} problem(s)")
        return 1 if errs else 0
    ap = argparse.ArgumentParser(prog="oresme bundle")
    ap.add_argument("project", type=Path); ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--id"); ap.add_argument("--title"); ap.add_argument("--author", default="oresme-lab")
    ap.add_argument("--license", default=DEFAULT_LICENSE, help="SPDX id; default CERN-OHL-P-2.0 (hardware); NOASSERTION = not chosen")
    ap.add_argument("--note", action="append", default=[], help="extra 'unproven' line")
    a = ap.parse_args(argv)
    m = assemble(a.project, a.out, id=a.id, title=a.title, author=a.author, license=a.license, notes=a.note)
    print(f"bundle {a.out}: class={m['evidence_class']} files={len(m['files'])} missing={len(m['missing'])} omitted={len(m['omitted'])}")
    return 0
