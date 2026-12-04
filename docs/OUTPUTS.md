# Delivery bundle (standard outputs)

Every finished project emits one folder, built by `oresme bundle PROJECT_DIR --out DIR` (`src/oresme/bundle.py`) from what the project actually produced. A bundle directory is also a registry design directory (`registry/<id>/`), so `oresme registry validate registry` and `oresme gallery build registry --out registry-gallery` consume it directly.

```
<id>/
  README.md        what it is, evidence class, PROVEN vs NOT PROVEN, contents, missing list
  manifest.json    registry schema + bundle_schema, harness version+hash, gates, unproven, proven[], missing[], omitted[], files{path:{sha256,bytes}}
  LICENSE.md       declared license (default CERN-OHL-P-2.0) + third-party provenance
  BOM.csv          part,qty,material,standard,source,datasheet,derating,status  (status UNVERIFIED unless source AND datasheet given)
  cad/             model.step, exploded.step, model.stl, model.3mf, parts_3mf/*.3mf, parts.json, materials.json, params.json, checks.json
  print/           PRINT.md (orientation, supports, material, slicer summary), print.3mf, print_oriented.stl, model_multimaterial.3mf
  electronics/     *.kicad_sch/.kicad_pcb/.kicad_pro, netlist, design.json, gerbers/, schematic svg
  firmware/        firmware sources (only if the project has any)
  sim/             REPORT.md (harness delivery report), motion gif/strip, mech.json, URDF, SPICE circuit + vectors
  test_plan/       TEST_PLAN.md (bench procedure); results go in test_plan/results/ once someone runs it
  renders/         contact_sheet.png (derived), preview_*.png, model.glb
```

## Honesty rules
- Absent things are listed in `manifest.missing` and the README, never fabricated. Every top-level directory must either contain files or appear in `missing`.
- Files over 40 MB are omitted and listed in `omitted` (e.g. per-part gcode is not bundled; PRINT.md carries the slicer summary).
- `contact_sheet.png` is generated from the renders; a generated `TEST_PLAN.md` is a generic template, labelled `GENERATED TEMPLATE`, and `test_plan_generated=true`.
- Evidence classes (concept < modelled < simulated < bench-tested < field-proven). Gate meaning: `geometry` = design model builds and is structurally checked (CAD valid solids / KiCad ERC + netlist equality); `simulation` = at least one requirement passed in a solver (SPICE, kinematics with collision), model values only. The bundler assigns at most `simulated`; `built`/`measured` are always false until a human adds evidence under `test_plan/results/` and edits the manifest.
- Every BOM line is `UNVERIFIED` unless the source BOM already carried a source and datasheet. The bundler never invents sourcing.

## `oresme bundle verify DIR` rejects
manifest failing the registry validator; missing/mismatched sha256; files not listed in the manifest; empty directories not listed under `missing`; `missing` entries that exist; bench-tested or higher without `test_plan/results*` or `test_plan/report*`; built/measured true below bench-tested; README prose claiming bench/field validation without a negation while the class is lower; BOM `VERIFIED` without source and datasheet; a generated test-plan template not flagged in the manifest.
The hash check detects accidental change and tampering with the folder but is not a signature: whoever edits both files and manifest can re-hash. Signing is future work.

## Registry
`lab/build_registry.py` regenerates `registry/` from lab outputs (skips existing bundles). Bench-tested+ entries need maintainer review of linked results (see DISTRIBUTION.md section 5).
