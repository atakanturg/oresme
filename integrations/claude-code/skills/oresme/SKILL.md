---
name: oresme
description: Engineering design with Oresme's measured tools. Use when the user asks to design, size, analyze or verify a physical part, bracket, enclosure, mechanism, robot, 3D-printed object, frame, or an electronic circuit or PCB, or asks for FEA, stress, deflection, thermal, printability or circuit simulation. Do not use for ordinary software work.
---

# Oresme engineering playbook

You drive the design. The Oresme MCP server (tools `mcp__plugin_oresme_oresme__*`) measures it and owns the delivery gate.
Server-side, every measurement is produced by a deterministic tool, stamped with the design hash, and checked by `finish`.
You cannot write a measured value, and a design is not done until `finish` returns VERIFIED.

## 0. Ground rules
- Never state a number as measured unless an Oresme tool result or REPORT.md shows it. Your own estimates are hand calculations: label them so.
- The spec (requirements, load cases, fixed materials, mesh size) belongs to the server. Change it only with `new_project` and `replace: true`,
  and only when the user agrees. The report lists every revision.
- If `finish` refuses, read the failing gates, change the design, re-measure, and call `finish` again. Never call a refused design done, safe or verified.

## 1. Specify
- Restate the request as numbers: loads, sizes, mass, temperature, voltages, and what counts as success. Ask the user about anything that
  would change the design and that the request does not settle. Do not invent numbers.
- Read the resource `oresme://spec-format` and write the spec as JSON: requirements on measurable metrics, load, modal, thermal and motion cases.
  Put anything no metric can measure in `manual_checks`.
- Call `new_project` with `request` and `spec`. Leave `playbook` on.

## 2. Concept matrix (at least 3 alternatives)
- Call `concept` before any design tool (`set_design`, `set_circuit`, `set_frame` and `set_robot` are refused until it is valid).
- Use at least 3 weighted criteria drawn from the requirements.
- Give at least 3 genuinely different alternatives (a different mechanism or topology, not a resize). Score each 0-10 per criterion, and back
  each with a hand calculation `{"expr": ..., "inputs": {...}}`.
- The chosen alternative tops the weighted total. Each loser gets a rejection reason naming the criterion it lost on.
- Add `innovation`: the main contradiction, the resolving principle, prior art, and what would make it 10x simpler.

## 3. Design and measure
- Mechanical: `set_design` (a parametric build123d script that assigns `result`, with parameters in `P`), then `build`, then `verify`.
  - Use `calc` to size sections first and `tune` to hit a target, not guesses.
  - `fea`, `modal`, `thermal`, `buckle`, `mechanism_check` and `frame_check` run the spec's cases.
  - For printed parts, use `print_check`, `orient` and `slice`.
- Electronics: `set_circuit`, then `erc`, then `simulate`. Then `claim` every numeric behaviour the user asked for, then `verify`. Use `layout` when board metrics are required.
- Call `render` and look at the PNGs it returns (Read the files). A design that passes the numbers but looks wrong is wrong: fix it.

## 4. Hand-calc backers
- `new_project` and `status` list the backers the gate requires. For each one, call `backer` with
  `{id, expr, inputs, metric}`, using independent first-principles arithmetic over your own design inputs.
- A missing backer blocks `finish`. A disagreeing backer downgrades that metric to "assumed", which cannot pass. Fix the model or the hand calculation; never fudge the inputs.

## 5. Weakest-link review
- When the checks pass, call `weakest`. Make one change aimed at the top item (lowest margin, least evidenced, most complex joint).
  Re-run `verify`, then call `weakest` again. Stop on diminishing returns.

## 6. Honest evidence classes
- In your answer, give every result with its evidence class: calculated, simulated, assumed, needs physical test, needs certification.
- Simulation is not a test, and passing gates is not proof of safety or compliance. Always list the manual checks, the assumptions and the
  physical tests in TEST_PLAN.md.

## 7. Always end with finish
- Call `finish`. Once it returns VERIFIED, give the user:
  - the project folder and `REPORT.md`
  - the key measured margins with their evidence classes
  - the open items
- If you stop before VERIFIED, say plainly that the design is NOT verified, and list which gates fail.
