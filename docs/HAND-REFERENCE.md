# Hand reference review (ours vs open-source printable hands)

Scope and honesty: sources were web summaries only (links in lab/refs/SOURCES.md); no CAD was downloaded or inspected. Items marked (unverified) come from page summaries or general practice, not from the references' CAD. Nothing here is proven on hardware; ours has only been checked geometrically (interference, closed-form tendon lengths).

## References
| Hand | Licence | Actuation | Notes that matter |
|---|---|---|---|
| InMoov hand + forearm (Langevin) | page does not state it; commonly CC BY-NC (unverified) | 5 finger servos + 1 MG996 wrist, all in forearm/hand base | braided line in clamped transparent tubes to the servo bed, spring at the servo bed for tension, 1.5 mm finger / 2 mm forearm walls, 30% infill, drilled line holes, silicone grease in wrist |
| Yeah Hand | CERN-OHL-S-2.0 hw, GPL-3.0 sw | 15 DOF from 5 tendon servos (ST3215HS bus servos) | TPU fingers (compliant, own return), printed palm, torque sensing for adaptive grasp, flange mounts |
| VulcanV3 | CC-BY-SA cad, MIT code | 23 direct-drive servos, no tendons | contrast case: avoids tendon problems by brute force servo count |
| Will Cogley bionic hand | not verified | servos in the forearm | forearm placement frees palm volume (unverified beyond that) |

Common thread: few actuators in a big forearm, tendons through tubes/ducts, compliance (TPU or springs) doing the return and the grasp adaptation, thin walls, no exotic joints.

## Ours vs them (blunt)
| Item | Ours (before) | Verdict |
|---|---|---|
| Joint design | tongue/fork + separate 3.2 mm pin, 0.2 mm radial clearance, 12 joints + CMC | stronger than InMoov-style print-in-place; fine. Keep |
| Tendon routing | closed-form guide bars, 1.7 mm holes, palm ducts, wrist ducts at y=-9.5 | good on paper; ducts far off the wrist axis make wrist-flex path change large |
| Spool sizing | core R 8.5 mm: 26.7 mm per 180 deg; grasp need 25-29 mm | **broken**: less than the middle finger grasp need (28.9), 0 margin even before the wrist. Full flexion (45-50 mm) was never reachable |
| Return elastic | dorsal channel + knot pocket per finger | fine in principle; elastic stiffness not sized (unproven) |
| Thumb | 4-DOF chain on a CMC boss with carved sweep notches | richer than InMoov; opposition checked only geometrically |
| Forearm | bowling-pin blank, belly at the servo rows, narrow at the elbow | wrong: servos need a wide bay, no taper logic, no visibility into the bay |
| Wrist | 2 pins, ducts 9.5 mm off axis | OK joint; routing penalty above |
| Palm | elliptic loft, dished, nothing soft | looked like a block; no flesh, no pad |
| Tolerances | 0.15-0.6 mm pin clearance gate | ok. Not validated on a real printer |
| Print orientation | not reasoned per part | open item (pins along layer lines; phalanges on their side) |

## Ranked changes
1. Spool: raise core to R 12 mm (37.7 mm take-up, 1.31x the worst grasp need). DONE. Full flexion still needs 1.6x more (>~50 mm): not reachable with a 180 deg servo; accepted, grasp pose only.
2. Forearm: monotonic taper (wide cuff at the elbow to the wrist) and open dorsal service windows over each servo row so servos, spools and cable paths are visible. DONE.
3. Palm: thicker heel (thenar/hypothenar swell) and a separate TPU palm pad seated in a 2.4 mm recess (outer surface unchanged). DONE.
4. Tendon ducts moved from y=-9.5 to -5.0 at the wrist. DONE. Chord model still gives ~14 mm worst-case wrist-flex path change (likely pessimistic); needs the servo/wrist to be commanded jointly. NOT SOLVED.
5. Return elastic sizing and tendon tubes (InMoov-style Bowden tubes between spool and palm). TODO.
6. Print-orientation plan per part and a printed test of one finger. TODO.
7. TPU finger-pad / compliant fingers (Yeah Hand) as an alternative to the elastic return. TODO.

## What I did not do
No hardware, no torque/force analysis of the tendons, no check that the servo spacing still lets 12 mm-wide servos plus wiring fit (cradles are modeled, wires are not).
