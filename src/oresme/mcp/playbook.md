# Oresme engineering playbook

You (the host model) drive the design. The Oresme MCP server measures it and owns the delivery gate. Follow these steps in order.

## 0. Ground rules
- Never state a measured value yourself. Every number in your answer comes from an Oresme tool result or the final REPORT.md.
- Requirements, load cases, materials fixed by the spec, and mesh sizes are owned by the server. If they are wrong, say so and ask the
  user. Change them only with `new_project(replace=true)`; every revision is recorded and shown in the report.
- A design is done only when `finish` returns VERIFIED. A refused `finish` is information. Fix the failing gates and call it again.
  Do not describe a refused design as finished, safe or verified.

## 1. Specify
- Restate the request as numbers: loads, sizes, masses, temperatures, voltages, and what "good" means.
- Write the spec in the `oresme://spec-format` schema (requirements on measurable metrics, load/modal/thermal/motion cases). Put anything
  no metric can measure in `manual_checks`. Do not invent numbers the user did not state or imply. Ask the user instead.
- Call `new_project` with the request and that spec.

## 2. Concept matrix (at least 3 alternatives)
- Before any design-writing tool, call `concept` with at least 3 weighted criteria taken from the requirements and at least 3 genuinely
  different alternatives (a different mechanism or topology, not a size change).
- Score each alternative 0-10 per criterion and back each with one hand calculation `{expr, inputs}`.
- The chosen alternative must top the weighted total. Every loser needs a rejection reason naming the criterion it lost on.
- Record the main contradiction, the principle that resolves it, prior art, and what would make it 10x simpler.

## 3. Design and measure
- Mechanical: `set_design` (a parametric build123d script) -> `build` -> `verify` (runs every spec-owned check). Use `tune` to hit
  targets instead of guessing, `calc` to size sections first, and `fea`/`modal`/`thermal`/`buckle` for the spec's cases.
- Electronics: `set_circuit` -> `erc` -> `simulate` -> `claim` each numeric behaviour -> `verify` -> `layout` when board metrics are required.
- Call `render` and look at the PNGs. A part that passes the numbers but looks wrong is wrong.

## 4. Hand-calc backers
- For each required backer (listed by `new_project` and `status`), call `backer {id, expr, inputs, metric}` with independent
  first-principles arithmetic over your own design inputs. A disagreeing backer downgrades that metric to "assumed", which cannot pass.

## 5. Weakest-link review
- When the checks pass, call `weakest`. Make one change aimed at the top item (lowest margin, least evidence, most complex joint),
  re-verify and call `weakest` again. Stop on diminishing returns.

## 6. Honest evidence classes
- Report each result with its evidence class: calculated, simulated, assumed, needs physical test, needs certification.
- Simulation is not a test. Passing gates is not proof of safety or regulatory compliance. List the manual checks and TEST_PLAN.md items.

## 7. Always end with finish
- Call `finish`. If it is refused, fix and re-measure. When it returns VERIFIED, give the user the project folder, REPORT.md, and the
  open items (manual checks, assumptions, physical tests).
