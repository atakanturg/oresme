# Detail and realism (what makes a model a believable product)

Status: guidance for the design agent. The `detail_score` metric is a deterministic QUALITY HEURISTIC about geometric structure.
It is not evidence of correctness, strength, manufacturability or "realism" in any engineering sense; it can be gamed with decorative
geometry, and a low score can be right for a genuinely simple part. Component checks match solid LABELS, so they check what you say you built.

<!-- agent-rules -->
DETAIL / REALISM (heuristic; applies to vague or "impressive" requests for products and assemblies):
- The easiest design that passes the numbers (two flat bars for a "robot arm", a plain box for a "case") is usually NOT what the user wants. Build what the real product is made of.
- A real product has housings (shells with walls, lids, lips), fasteners (screws, nuts, standoffs, bearings, pins - use standard_parts), fillets and chamfers on edges,
  cable routes (channels, clips, grommets, strain relief), and mounting features (bosses, ribs, pockets, slots, bolt circles). Different parts are different materials where they would be.
- Label EVERY solid with what it is ('shoulder_servo', 'base_bearing', 'link1_ribbed', 'screw_m3_2'): checks match labels, and unlabelled s0/s1 cannot be credited.
- Slabs (plain boxes with <= 6 faces) are flagged. Shape them: fillet edges, pocket and rib them, bore them, split into housing + cover.
- Call `detail_check` after `build`: it lists the detail_score breakdown, the slabs, and WHICH expected components of the object class are missing, with a hint for each.
  Add the missing components as real solids (not renamed boxes). Do not add geometry that fights a stated requirement (mass, size, fit, clearance): those win.
- If the spec turned the detail gate on, `finish` fails until detail_score, the distinct-part count and the component checklist pass.
<!-- /agent-rules -->

## Why these features
- Parts and distinct parts: real products are assemblies; identical copies (four screws) count once.
- Faces, rounds and chamfers: injection moulding, casting and machining all need edge breaks; sharp box edges are a tell of a placeholder.
- Holes and bores: every joint is a fastener, bearing seat or shaft bore.
- Materials: housing, fasteners, pads and electronics are not the same stuff.
- Bounding-box fill: a part that fills ~100 % of its (oriented) bounding box and has <= 6 planar faces is a slab.

## Weights (tools/detail.py SCORE_WEIGHTS, out of 100)
distinct parts 25, face count 15 (log scale 6..300), round+chamfer share 20 (full at 15 % of faces), holes 10, materials 10, non-slab share 20.
