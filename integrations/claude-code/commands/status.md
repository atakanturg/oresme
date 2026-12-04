---
description: Show the current Oresme project's requirements, measured evidence, stale items and delivery state
argument-hint: "[project folder]"
---

Call the Oresme `status` tool (pass `project: "$ARGUMENTS"` if a folder was given, otherwise omit it). Summarize it for me:

- each requirement with its measured value, evidence class, and pass, fail or unmeasured
- stale measurements, which belong to an older design hash
- whether the project is delivered (`finish` returned VERIFIED), and the path to REPORT.md if it is
- the next tool calls needed to reach a passing `finish`

Report only what the tool output shows. Do not estimate any missing measurement.
