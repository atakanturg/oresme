# Oresme: product description

Status: pre-release (version 0.0.1, first public release planned as 0.1.0). Source of truth for features is the code under
`src/oresme`; this page summarises it. See [README.md](../README.md) for the full feature list and honest status.

## What it is

Oresme is a free, local engineering agent for physical products: parts, mechanisms, circuits and 3D prints.
You describe what you want in plain language. An AI you already use (Claude Code, Codex CLI or a local Ollama model)
writes the design by calling real engineering tools: parametric CAD, finite-element analysis, SPICE, KiCad,
a slicer. Oresme then measures the result with fixed, deterministic checks and writes a report that says what was
verified and what was not.

The core rule: **the AI can change the design, it cannot change how the design is measured.**

## Who it is for

- Engineers, makers and students who already pay for Claude Code or Codex (or run Ollama) and want that AI to do
  first-pass CAD, circuit and print work with numbers they can check.
- People who need an honest starting point, not a certified design. Oresme output is modelled or simulated, never
  built or measured by Oresme itself.

It is not a replacement for Fusion 360, SolidWorks or Altium, and it is not a safety or compliance tool.

## How it works

Loop: Specify -> Design -> Execute -> Simulate -> Validate -> Improve -> Deliver.

1. **Specify.** `oresme plan` turns a prompt into `BRIEF.md`: requirements with provenance, assumptions, and at most
   three questions. Requirements, materials, load cases and standards then live in a harness-owned spec the model
   cannot edit.
2. **Design.** The provider (Claude Code, Codex or Ollama, see `src/oresme/providers/`) runs as the agent. It writes
   design code and calls tools (`src/oresme/agent/tools.py`, `src/oresme/tools/`).
3. **Execute and simulate.** Tools build the CAD (build123d), mesh and solve FEA (gmsh + scikit-fem), run SPICE
   (ngspice), KiCad ERC/DRC (kicad-cli), slicing (PrusaSlicer, when installed) and kinematic checks.
4. **Validate (deterministic gates).** Only tools write to the measurement ledger. Each entry carries the hash of
   the design it measured, so stale numbers cannot satisfy a requirement. Delivery is decided by the gate, not by
   the model's claim; assumed or untested values never count as a pass (`src/oresme/harness/validation.py`).
5. **Improve.** The agent iterates against failing checks. Optional 1-D tuning (`harness/tune.py`) drives a metric to
   a target.
6. **Deliver.** `oresme bundle` writes a standard folder (see "What you get").

### Playbook (hard tasks)

For hard briefs the harness can require four checkable artifacts before delivery (`harness/playbook.py`):
a concept matrix (at least three alternatives, scored, with a hand calculation each and a reason for each rejection),
first-principles backers (hand calculations compared with the model; a disagreement downgrades the metric to
"assumed"), and a weakest-link refinement step. These show the reasoning was done in checkable form. They do not prove
the design is right.

### Visual review

`tools/visual_review.py` measures how a model looks from its STEP/GLB: silhouette, symmetry, part visibility, floating
parts and proportions against a canon for humanoids, hands, heads and lamps. For those classes it can block delivery;
for others it is advisory. It is an appearance check, not a strength or function check.
See [VISUAL-REVIEW.md](VISUAL-REVIEW.md).

### Evidence classes

Every result carries one class: `concept < modelled < simulated < bench-tested < field-proven`.

- **modelled**: the model builds and passes structural checks (valid CAD solids, or KiCad ERC plus netlist equality).
- **simulated**: at least one requirement passed in a solver, using model values.
- **bench-tested / field-proven**: need a person to build, measure and attach results. Oresme never assigns these.

The registry validator (`oresme registry validate`) rejects manifests that over-claim.

## Domains

- **Mechanical**: parametric CAD, B-rep measurements, linear static FEA with convergence checks, modal, buckling,
  steady thermal, DFM metrics, assemblies (mates, interference, BOM), gear and four-bar motion, material comparison.
- **Actuators and robots**: motor sizing, torque-speed, gear ratio, thermal check, leadscrew and belt drives,
  battery runtime, URDF-style robot description with kinematic checks.
- **3D printing**: orientation search, overhang, bridge, bed contact, warp and thin-feature checks; real slicing
  through headless PrusaSlicer when installed; FDM and resin rules.
- **Electronics**: circuit DSL to KiCad schematic and SPICE netlist, AC/operating-point/transient metrics, E-series,
  worst-case and Monte-Carlo runs, part ratings gates, ERC/DRC, auto-placed and auto-routed PCB with Gerbers and STEP.

## What you get

One folder per project (`oresme bundle PROJECT --out DIR`, spec in [OUTPUTS.md](OUTPUTS.md)):

- `README.md` with the evidence class and a PROVEN / NOT PROVEN list
- `manifest.json` with gates passed, unproven items, missing items and a sha256 for every file
- `BOM.csv` (every line `UNVERIFIED` unless a source and datasheet were given)
- `cad/` STEP, STL, 3MF, parts and mass data; `print/` print-ready 3MF and `PRINT.md`
- `electronics/` KiCad project, netlist, Gerbers; `sim/` `REPORT.md`, SPICE, URDF, motion strips
- `test_plan/TEST_PLAN.md` (a generated bench template, labelled as such); `renders/` previews and `model.glb`

Anything absent is listed in `missing`, never faked. `oresme bundle verify` checks the folder against its manifest.
Neutral formats (STEP, KiCad, Gerber, 3MF) are the path into Fusion 360, SolidWorks, Onshape, Altium and slicers.
They have not yet been opened in those tools as part of testing.

## Example results (registry/)

Thirteen designs, all produced by the Oresme lab. None has been built or measured.

| Design | Class | What is actually shown |
|---|---|---|
| Non-inverting amplifier, gain 11 | simulated | ERC clean, simulated netlist equals KiCad netlist, 3 requirements pass in SPICE |
| Full-wave bridge rectifier | simulated | ERC clean, netlist match, 2 requirements pass in SPICE |
| CE amplifier, lossy integrator, max-flat low-pass | simulated | same gates as above (model values) |
| Planetary gearbox, inline-4 engine, 6-axis arm, pan-tilt gimbal, 450 mm quadcopter | modelled | CAD assembly builds as valid solids with per-part mass |
| Humanoid hand (56 parts), head and neck, waist | modelled | same; visual review calibration in VISUAL-REVIEW.md |

Every mechanical entry lists open items such as unverified BOM lines, untested strength and fatigue, and catalogue
actuator values. Licences in the manifests are currently `NOASSERTION` (see the release checklist).

## Install and price

Oresme is free and open source (Apache-2.0 code, CC-BY-4.0 knowledge packs, CERN-OHL-P-2.0 default for hardware).
There is no hosted service, account or telemetry. You pay only for the AI you already use: a Claude Code or Codex
subscription, or nothing extra with a local Ollama model.

```sh
sh scripts/install.sh      # from a clone; Python 3.11+, uses uv, pipx or a private venv
oresme setup               # detects claude / codex / ollama
oresme doctor              # lists missing tools (KiCad, ngspice, PrusaSlicer) with fix hints
oresme new "..."           # first project
```

**Inside Claude Code, Codex or Cursor.** `oresme mcp` is a stdio MCP server, installed with the `oresme[mcp]` extra. It exposes
the same tools the built-in agent uses, plus `new_project`, `status`, `render` and a server-side `finish` gate. Claude Code users
install the plugin with `/plugin marketplace add atakanturg/oresme` and `/plugin install oresme@oresme`. The plugin bundles the MCP
server, a playbook skill and `/oresme:new` and `/oresme:status`. Codex users run `codex mcp add oresme -- oresme mcp` and add the
AGENTS.md and the skill from `integrations/codex/`.

In this mode the host model drives the design and writes the spec. The spec goes through Oresme's validator, and every revision is
recorded in the report. Measurements, the ledger and the delivery gate stay on Oresme's side, and no tool accepts a measured value.
See [INTEGRATIONS.md](INTEGRATIONS.md).

A one-line `curl | sh` install and PyPI package wait on the public repository and name check
([RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md)). macOS and Linux are supported; Windows is best-effort through Docker.

## Architecture overview

- `src/oresme/cli.py`, `app/`: CLI (`setup`, `plan`, `new`, `edit`, `review`, `export`, `print`, `bundle`,
  `gallery`, `registry`, `ui`) and a local web app bound to 127.0.0.1.
- `providers/`: adapters for Claude Code, Codex CLI and Ollama. Credentials stay in the provider's own CLI.
- `mcp/`: `oresme mcp`, the stdio MCP server. Its tools are generated from the agent's tool boxes, and it holds a signed per-project
  state and the server-side finish gate. `integrations/` holds the Claude Code plugin and the Codex files. The marketplace catalog is
  `.claude-plugin/marketplace.json`.
- `agent/`: the tool-calling runner, state, analysis and the delivery report.
- `harness/`: spec, requirements, rules, validation gates, playbook, visual loop, tuning.
- `tools/`: CAD, FEA, SPICE, KiCad/PCB, printing, actuators, robots, visual review. Agent-written code runs in a
  subprocess with a scrubbed environment; `--sandbox docker` adds a no-network, read-only container for CAD.
- `bundle.py`, `registry.py`: delivery bundles and the registry validator.
- `knowledge/`: rule-of-thumb design packs shipped with the wheel. `lab/` (experiments) does not ship.
- `site/`: the static public site, built by `scripts/build_site_release.py`.

Details: [ARCHITECTURE.md](ARCHITECTURE.md), [DISTRIBUTION.md](DISTRIBUTION.md), [DECISIONS.md](DECISIONS.md).

## Current limitations

- Not computed: fatigue, creep, contact, bolted joints, plasticity, EMC, thermal runaway, regulatory compliance,
  real manufacturing outcomes. These appear as manual checks, never as passes.
- FEA covers planar face loads and supports only; peak stress near singularities depends on the mesh.
- Motor and chip tables hold typical values not checked against current datasheets.
- Exported files have not been opened in Fusion 360, SolidWorks, Onshape or Altium.
- Lab results so far do not show that the harness makes a model design better: the remaining valid comparisons are
  single exploratory runs with no passing designs (`lab/runs/resume-lowtier-20261029/summary.md`).
- Docker sandboxing covers only the CAD worker and has not been tested against a real daemon in CI.
- Not yet public: no PyPI package, no public repository URL, licence choice per registry design pending.

Oresme's checks are not proof of safety or compliance. Read each `REPORT.md`.
