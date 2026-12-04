# Engineering work in this project: use Oresme

For any physical design work, use the `oresme` MCP server tools. That covers parts, brackets, enclosures, mechanisms, robots, frames,
3D-printed objects, circuits and PCBs, and analysis such as FEA, thermal, printability and circuit simulation.
Register the server once with `codex mcp add oresme -- oresme mcp` (see docs/INTEGRATIONS.md in the Oresme repository).

## Trust model
- You design. Oresme measures. Every measurement comes from a deterministic Oresme tool and is stamped with the design hash.
- You cannot write a measured value. Never present your own estimate as measured.
- `finish` runs the delivery gate on the server. It refuses and lists the failing gates until they pass. A design is done only when
  `finish` returns VERIFIED.
- The spec (requirements, load cases, fixed materials) belongs to the server. Revise it only with `new_project` and `replace: true`, and
  only with the user's agreement. Every revision is recorded in the report.

## Playbook (follow in order)
1. **Specify.** Restate the request as numbers. Ask the user about anything that would change the design. Read resource
   `oresme://spec-format`, write the spec JSON, and call `new_project` with the request and the spec. Unmeasurable needs go in `manual_checks`.
2. **Concept matrix, 3 or more alternatives.** Call `concept` before any design tool.
   - Use at least 3 weighted criteria taken from the requirements.
   - Give at least 3 genuinely different alternatives. Score each 0-10 per criterion and back each with a hand calculation `{expr, inputs}`.
   - The chosen alternative must top the weighted total. Give each loser a rejection reason.
   - Record the contradiction, the principle that resolves it, prior art, and what would make it 10x simpler.
3. **Design and measure.**
   - Mechanical: `set_design`, then `build`, then `verify`. Use `calc` and `tune` rather than guessing. Use `fea`, `modal` and `thermal` for the spec cases.
   - Electronics: `set_circuit`, then `erc`, `simulate`, `claim` and `verify`.
   - Call `render` and look at the images.
4. **Hand-calc backers.** For each required backer, call `backer` with independent first-principles arithmetic. A disagreeing backer
   downgrades the metric to "assumed", which cannot pass.
5. **Weakest-link review.** Call `weakest` and make one change aimed at the top item. Re-verify, then repeat until returns diminish.
6. **Honest evidence classes.** Report results as calculated, simulated, assumed, needs physical test, or needs certification.
   Simulation is not a test, and passing gates is not proof of safety.
7. **Always end with `finish`.** On VERIFIED, report the project folder, REPORT.md, margins with their evidence classes, manual checks and
   physical tests. If `finish` is refused, fix the design and retry, or state plainly which gates still fail.

Long tools (FEA, meshing, slicing) can take minutes. Keep `tool_timeout_sec` high in the server config.
