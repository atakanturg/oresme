---
description: Start an Oresme engineering project from a plain-language request and carry it through to the finish gate
argument-hint: <what to design, with numbers>
---

Design this with Oresme, following the `oresme` skill (playbook) step by step:

$ARGUMENTS

1. Restate the request as measurable requirements. Ask me about anything that would change the design and that the request leaves open. Do not invent numbers.
2. Read `oresme://spec-format`, write the spec, and call the Oresme `new_project` tool.
3. Work through `concept` (3 or more alternatives), design, `build`/`simulate`, `verify`, `render` (look at the images), `backer`, and `weakest`.
4. End with `finish`. Report the project folder, REPORT.md, measured margins with their evidence classes, and the open items. If `finish` refuses, fix the design and try again, or tell me exactly which gates still fail.
