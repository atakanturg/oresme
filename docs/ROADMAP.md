# Roadmap (draft)

## Done (in the repo today)
- Providers: Claude Code CLI, Codex CLI and Ollama (`app/detect.py`).
- Harness core: spec, rules, hash-stamped ledger, gate, history, intent compiler, review.
- Mechanical: build123d CAD, FEA, modal, buckling, thermal, DFM, tuning, assemblies, mechanisms, materials, STEP/IGES/3MF/DXF exports.
- 3D printing: orientation and checks, PrusaSlicer slicing when installed.
- Actuators and robot description with motor sizing and kinematic checks.
- Humanoid concept studies: a 4-axis shoulder/arm with offline sampled-path checks, plus a 12-joint biped lower-body package with CAD, URDF/SDF, and programmed motion. These are software-only feasibility models; the biped package does not prove gait or balance.
- Low-tier benchmark reports record raw/harness outcomes, token/call use, source integrity, and budget overruns. Current results are n=1 and do not establish harness uplift.
- Electronics: circuit DSL to KiCad and SPICE, ngspice metrics, ERC/DRC via kicad-cli, auto PCB with Gerber output,
  chip parts, power analyses, ratings gates.

## Next
1. Providers: API providers and llama.cpp.
2. Coverage gaps in `docs/COVERAGE.md`, in its build order: standards parts and fits, tolerance stack-up, motor and gearbox
   sizing from a checked database, dynamic multi-body/contact simulation beyond current rigid-link checks, PCB fab-DFM and impedance, op-amp and
   regulator realism, buck/boost design, BOM and sourcing snapshot, firmware build and simulation, sheet metal and
   injection-mould DFM.
3. Nonlinear FEA (contact, bolts, plasticity) via a solver such as CalculiX, after the modal and thermal work is validated.
4. Robotics: contact-aware gait/balance simulation, verified actuator models, ROS 2 hardware interfaces (ROS 2 and Gazebo are not native on macOS), and firmware (PlatformIO).
5. Cross-discipline change propagation (typed interfaces between CAD, PCB and firmware projects).
6. Desktop app (the web UI in `docs/UI.md` is the MVP).
7. Distribution (oresme.dev).

Open questions: license/IP distribution model; which logic (if any) is hosted; benchmark suite design.
