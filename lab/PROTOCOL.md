# Lab protocol (ongoing)

Cycle per discipline: LEARN -> BUILD -> COMPARE -> IMPROVE HARNESS -> repeat with new references.

Delegation tiers (cost-aware):
- Small/mechanical (inventory, license checks, file fetching, format conversion): Haiku, low effort, bounded prompt.
- Research (how professionals do X): Sonnet, source-cited knowledge pack in knowledge/<discipline>.md ending in
  machine-checkable rules; rules enter harness/rules.py with source + tier (gate|advice). Weak sources are flagged.
- Building: the strongest available model through the Oresme harness, tool-less + empty cwd (isolated=True).

Blind comparison rules (enforced in code where marked):
1. Task spec = functional envelope + load case + material + targets derived from the reference's MEASURED performance
   (never its geometry). Authored once, hashed, identical for every builder.            [task sha in registry]
2. Spec/brief is audited for reference ids, names, URLs, file names, file-hash prefixes; leak => refuse to run. [code]
3. Builder runs isolated (no tools, no network, empty cwd); everything it saw/wrote is audited afterwards.     [code]
4. Reference and built parts are measured by the SAME functions (measure_all); no hand-picked numbers.        [code]
5. Every build and compare is appended to a hash-chained registry; tampering is detectable.                  [code]
6. Reference must meet its own spec; if not, the task is flawed and is fixed in a NEW task version, never in place.
7. Memorisation risk is irreducible for famous designs: each task carries a rating; high-risk tasks get a
   dimension-perturbed twin and are reported separately.
8. Comparisons are reported blunt and symmetric: pass/fail per requirement, winner per directional metric. No narrative.
9. Reference licenses are read verbatim before use; unclear => dropped. Third-party files stay out of git.
Known limits: STL-only references support geometry metrics, not FEA; hand-authored targets need review for fairness.
