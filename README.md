# Oresme

An engineering agent for physical products. You describe a part, circuit or mechanism in plain language. An AI
you already have (Claude Code, Codex CLI or Ollama) writes the design through deterministic engineering tools.
Oresme measures the result itself and reports what it verified and what it did not.

Loop: Specify -> Design -> Execute -> Simulate -> Validate -> Improve -> Deliver

Start here: [docs/QUICKSTART.md](docs/QUICKSTART.md) (install, first project, export, print, UI).

### Use it inside Claude Code or Codex

Oresme also runs as an MCP server, so you can design from the agent you already use, in its own UI. The host model drives,
and Oresme measures and enforces the finish gate on its side. Install `oresme[mcp,cad]` first
(`uv tool install "oresme[mcp,cad]"`, or `uv tool install -e ".[mcp,cad]"` from a clone).

- **Claude Code** (plugin with the MCP server, a playbook skill, and `/oresme:new` and `/oresme:status`):
  `/plugin marketplace add atakanturg/oresme`, then `/plugin install oresme@oresme`.
  On recent versions, `/plugin install oresme --marketplace atakanturg/oresme` does it in one step.
- **Codex CLI:** `codex mcp add oresme -- "$(which oresme)" mcp`. Then copy `integrations/codex/AGENTS.md` and the skill
  in `integrations/codex/skills/oresme`.
- **Cursor and other MCP clients:** run `oresme mcp --root <projects dir>` over stdio.

`oresme setup claude|codex` prints these commands. Add `--apply` to register the MCP server through the host CLI; without it, Oresme changes nothing.
Details, the trust model and limits: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## What it does today

**Mechanical (CAD, analysis)**
- Parametric CAD with build123d; B-rep measurements (geometry, feature checks).
- Linear-elastic static FEA (gmsh + scikit-fem), with mesh-convergence and equilibrium checks; validated against beam theory.
- Modal (natural frequencies), linear buckling and steady thermal conduction (`tools/modal_thermal.py`).
- Mesh-based DFM metrics, 1-D tuning of a geometry or FEA metric to a target (`harness/tune.py`).
- Assemblies: mates, patterns, placement, interference and gap checks, BOM; gear-pair motion sweeps; four-bar mechanisms.
- Materials: a curated table, `compare_materials` across candidates, multi-material parts (`tools/multimat.py`).
- Export: STEP, IGES, STL, 3MF, DXF, SVG, glTF, BREP.

**Actuators and robots**
- Motor sizing from a motor table: required torque, torque-speed, stepper pull-out, gear-ratio selection, RMS torque and
  thermal check, leadscrew and belt drives, battery runtime (`tools/actuators.py`).
- Robot description (URDF-style) with kinematic checks (`tools/robot.py`, `t_set_robot`, `t_robot_check`).

**3D printing**
- Orientation search, overhang / bridge / bed-contact / warp and thin-feature checks (`tools/print3d.py`).
- Real slice through headless PrusaSlicer when it is installed (`tools/slicer.py`); the slicer's numbers are labelled SIMULATED.
- FDM and resin rules in `harness/rules.py`.

**Electronics**
- Circuit DSL -> KiCad schematic and SPICE netlist (`tools/circuit.py`); ngspice AC, operating-point and transient metrics.
- Chip parts and power analyses (`tools/parts.py`, `tools/power.py`), E-series rounding, worst-case and Monte-Carlo runs.
- Ratings gates on parts (voltage, current, power limits from the part table).
- KiCad ERC and DRC through kicad-cli; auto-placed and auto-routed PCB with Gerber and drill output, STEP of the board.

**Intent and review**
- Intent compiler: `oresme plan` writes BRIEF.md (requirements with provenance, assumptions, at most three questions).
  `oresme new --plan ask|auto|off`, `--decompose` (one project per subsystem), `--variants N` (compare measured concepts).
- `oresme review` writes REVIEW.md: a design checklist with follow-up prompts.

**Interop**
- Neutral formats are the path to other tools: STEP for Fusion 360, SolidWorks, Onshape and Inventor; KiCad project,
  Gerbers and STEP for Altium; 3MF/STL for slicers; netlists and BOM for SPICE and procurement.
- Native files (`.f3d`, `.sldprt`, `.PcbDoc`) are closed and are not read headless; export from the vendor app.

**Start and design**: `setup`, `plan`, `coach`, `new`, `edit`.
**Inspect and validate**: `doctor`, `review`, `testplan`, `list`, `open`.
**Export and deliver**: `export`, `print`, `gallery`.

Run `oresme --help` for the grouped command guide, then `oresme <command> --help` for that command's options.
The advanced `lab`, `registry`, `bundle`, and `ui` commands are listed there too.

## Integrity rules

The agent can change the design. It cannot change how the design is measured.
- The model never supplies a measurement. Only tools write the measurement ledger.
- Requirements, material, load cases and standards are fixed by the harness-owned spec.
- Each ledger entry carries the hash of the design it measured; stale measurements cannot satisfy a requirement.
- Delivery is decided by the gate, not by the model's claim. Assumed or untested values never count as a pass.
- Typical values come from curated files in the repo (`harness/defaults.json`, the motor table, the part table), not from prompts.

Details and the test that guards each rule: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Honest status

- **Tests:** See [CONTRIBUTING.md](CONTRIBUTING.md) for the per-file test runner. The tests exercise the engineering checks
  and project workflows.
- **Lab:** tasks are scored against fixed independent checks (including held-out and finer-mesh cases). The low-tier
  summary at `lab/runs/resume-lowtier-20261029/summary.md` separates evidence-valid pairs from source-tainted,
  over-budget, and incomplete runs. Its remaining valid comparisons are exploratory n=1 runs with different raw and
  harness workflows; they show no passing designs and do not establish harness uplift.
- **Browser checks:** Chrome smoke tests cover the staged site, including its walkthrough and sample download.
  The local app's project overview, requirements, exports and history were opened in Chrome at desktop and mobile widths.
- **Not checked in other tools:** exported STEP, Gerber and other interchange files have not been opened in Fusion 360,
  SolidWorks, Onshape or Altium.
- **Typical values:** the motor database and the chip models hold typical values that are not verified against current
  vendor datasheets. Treat them as starting points.
- **Not computed:** fatigue, creep, contact, bolted joints, plasticity, EMC, thermal runaway, regulatory compliance,
  and real manufacturing outcomes. These appear as "manual checks" or as pointers, never as passes.
- **Scope of FEA:** planar face loads and supports only. Peak stress near singularities is mesh-dependent.

Oresme's checks are not proof of safety or compliance. Read each REPORT.md for what was verified and what was not.

## Documentation

- [docs/QUICKSTART.md](docs/QUICKSTART.md): install, link your AI, first project, edit, export, print, UI
- [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md): Claude Code plugin, Codex, other MCP clients; trust model and limits
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the harness, the ledger and the integrity rules
- [docs/COVERAGE.md](docs/COVERAGE.md): what is covered, what is missing, and the build order for gaps
- [docs/UI.md](docs/UI.md): the local web app design and its MVP subset
- [docs/ROADMAP.md](docs/ROADMAP.md): planned work
- [knowledge/](knowledge/): design knowledge packs for mechanical, electronics and printing (rules of thumb, not standards)
