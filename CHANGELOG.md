# Changelog

Keep a Changelog format; SemVer.

## Unreleased
- Added `oresme mcp`, a stdio MCP server (extra `oresme[mcp]`, MCP Python SDK v2). Its tools are generated from the agent tool boxes, and it adds `new_project`, `status`, `render` and a server-side `finish` that refuses with the failing gates. Per-project state and the ledger are HMAC-signed. The playbook and knowledge packs are exposed as resources and prompts.
- Added a Claude Code plugin (`integrations/claude-code`, marketplace `.claude-plugin/marketplace.json`) with a playbook skill and `/oresme:new` and `/oresme:status`, and Codex files (`integrations/codex`: config.toml, AGENTS.md, skill). `oresme setup claude|codex [--apply]` prints or registers the MCP server. See docs/INTEGRATIONS.md.
- Packaging: sdist `include` uses rooted patterns (no `site/`, `lab/` or `registry/` files in the sdist). Added docs/RELEASE-CHECKLIST.md with dry-run results.
- `joint_origin_far` now measures to the joint axis line; wired in as an export warning and advisory rule J-JNT-10 (`joint_origin_far_count`). Robot-arm flags were false positives (on-axis origins). Regenerated the quadcopter multimaterial 3MF (duplicate part names) and the humanoid-hand GLB (palm_pad).
- Fixed GLB part naming for assemblies with identical motors (quadcopter motor 1-3 bell/magnets/shaft were exported as motor_4_*): part names are now matched uniquely by centre of mass then volume, and the parts.json sidecar is written before the GLB is built. New check `joints.joint_origin_far` flags a part whose joint origin is far from its own bbox.
- PCB placer: ceramic input caps weighted 2.5x in the hot-loop pull; the connector-side orientation is chosen by estimated routed length (Manhattan spanning tree per net) plus hot-loop excess.
- PCB layout: input and output connectors go on opposite board edges (left to right flow, picked by cost over both orientations), connectors slide in against the board body, reference text takes the first free seat around its part, ceramics above 4.7u use 1206.
- E-REG-1 also fails when `spec.sim.output_rails == 1` and the design has more than one switching regulator without `parallel_reason`.
- PCB: power inductors now use a compact shielded SMD footprint with a 3D body (Bourns SRP5030T / SRP6060FA / SRP1050WA, chosen by the part's `isat`/`current`/`i` or the catalogue saturation current) instead of the model-less 12x12 mm footprint. New gate E-REG-1 (`parallel_regs`) rejects switching regulators that share a feedback net or one output rail unless a `parallel_reason` is stated.
- CLI: a bare install (no `cad` extra) prints an install hint instead of a numpy traceback; `--version` and `doctor` still work.
- Added Lenis scrolling, continuous hero motion, and automatic showcase playback. Streamlined the homepage controls and removed the splash.
- Rewrote the drone walkthrough as a short user prompt, check summary, and file list. Added a one-time logo splash and changed examples to single-pass playback.
- Replaced the walkthrough with a quadcopter session and added canonical search metadata and a manual GitHub Pages release workflow.
- Refined the website with a neutral palette, a new wordmark, replayable hero motion, and individual gallery playback controls.
- Simplified the local workspace with project search, a guided or direct build, check summaries, and dedicated file and activity pages. Guided builds retain the original request and label suggested defaults.
- Added clearer walkthrough and sample links to the website homepage.
- Successful edits archive the previous exports, print files, and superseded CAD or PCB files. Failed edits leave print and manufacturing settings on the installed revision.
- Delivery reports require the current design files before marking a result verified. The website walkthrough restores keyboard focus on Back and Forward.
- Added a downloadable gearbox sample and a checked static-site release artifact.
- Grouped the CLI help by workflow. Project reports now display requirement targets, measured values and evidence sources separately in the local app.
- Delivery reports use the finish gate’s active requirements and list files produced for the current design. A failed FreeCAD conversion preserves the previous native project.
- Added: delivery bundle (`oresme bundle PROJECT --out DIR`, `oresme bundle verify DIR`, docs/OUTPUTS.md); populated `registry/` (13 bundles, all modelled/simulated, none built or measured) via `lab/build_registry.py`; gallery detail pages with file://-safe GLB viewer; `--sandbox none|docker` (`oresme.sandbox`); `oresme --version`; Linux hints in `oresme doctor`.
- Changed: wheel ships `knowledge/` (`oresme.knowledge_dir()`); core install no longer imports numpy for `--version`/`doctor`; `cad` extra now includes gmsh, scikit-fem, pint; KiCad CLI found on PATH on Linux.
- Added: `oresme doctor` checks for python, PrusaSlicer, mujoco; design registry (`oresme registry validate`, `oresme gallery build`).
