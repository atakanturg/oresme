# Design for 3D printing (FDM and SLA) - Oresme knowledge pack

Confidence: numbers are widely repeated vendor/community rules of thumb (sources named where one was found), not standards. Anything marked (assumed) is our own judgement. Always print a calibration coupon: printers differ by +-0.2 mm.

<!-- agent-rules -->
KEY RULES FOR PRINTED POLYMER PARTS (verify with print_check / orient / slice; never estimate):
- Orientation first: pick the build direction before shaping. Layers are the weak plane (Z strength ~30-55 % of XY): keep the main tensile/bending axis IN the layer plane, never across layers.
- Overhang <= 45 deg from vertical prints unsupported; a flat ceiling bridge should span <= 10 mm. Turn horizontal ceilings into 45 deg chamfers, arches or teardrops; round or chamfer the first-layer edge (elephant foot) not the top.
- Walls: multiples of the 0.45 mm extrusion width (0.9, 1.35, 1.8 mm); min printable 0.8 mm, structural >= 1.2-2 mm. Nothing thinner than the 0.4 mm nozzle exists.
- Holes print 2-4 % small (+0.1 to 0.3 mm): model clearance holes at d+0.2..0.4; horizontal holes > 6 mm use a teardrop/diamond top. Slip fit +0.2-0.3 mm per side, press fit 0 to +0.1, moving gaps >= 0.3 mm, print-in-place >= 0.4 mm.
- Large flat first layers in ABS/ASA/PA warp: round the corners, add a brim, avoid long thin plates; keep PLA/PETG parts small enough for the bed.
- Load paths: fillets >= 1-2 mm at internal corners (stress concentration), ribs/gussets instead of thick solid, screw bosses with wall >= 2 mm; threads M3+ via heat-set inserts (hole = insert OD - 0.1..0.2) or captive nuts rather than printed threads.
- Prefer a design that prints without supports in its best orientation; if supports remain, keep the supported surfaces non-critical.
- ROBOT HANDS/ARMS/PRINT-IN-PLACE: model ONE assembly (separate solids for every phalanx, pin, servo body, shell half), never loose parts. Moving gaps 0.3-0.4 mm radial and >= 0.3 mm axial; a gap of 0.02-0.28 mm between parts welds in print (print_check flags the fuse zone). Finger = 3 phalanges with a separate 2-3 mm pin (hole pin+0.25), palm-side tendon channel (filleted, pulley r >= 4 mm), elastic return, knot pocket; servo pockets = body+0.3 with real servo solids, M2/M3 bosses or inserts. Split parts at joint axes so each prints flat; 45 deg chamfers on axle heads and gears; no bevel gears in print-in-place. Link/joint names follow lab/projects/humanoid/robot.json (shoulder_yaw, shoulder_pitch, elbow_pitch, wrist_pitch, hand; mm, deg, g) with mass and COM per link.
<!-- /agent-rules -->

## 1. Orientation, strength, anisotropy
- FDM parts are orthotropic: strength along the extrusion path is near bulk; across layers (Z) it is the weld between layers, ~30-55 % of XY (PLA Z 15-30 MPa vs XY 40-60). https://facfox.com/docs/kb/how-3d-printing-direction-orientation-affects-strength ; https://formlabs.com/blog/isotropy-in-3d-printing-comparing-fdm-sla-sls/
- Rule: layers parallel to the principal tensile/bending stress. A cantilever bracket prints lying on its side/flat, not standing up. A hook/clip that flexes should flex within the layer plane or along its length, not by peeling layers.
- Tradeoffs: the strongest orientation may need supports; compare via `orient`. Prefer one extra wall (4 walls) over 100 % infill: perimeters carry most of the load, infill beyond ~40 % adds mass faster than stiffness (assumed).
- Resin/SLA is near-isotropic after cure but brittle; orient to minimise cross-section per layer (peel force) and tilt faces 15-45 deg. Hollow large solids with 2 mm walls and >= 2 drain holes of 3.5-4 mm.

## 2. Overhangs and bridges
- <= 45 deg from vertical is safe on most printers; cohesion degrades around 50-60 deg. https://printpal.io/docs/3d-printing-design-guide ; https://fab.cba.mit.edu/classes/863.20/CBA/people/group/reports/3d.html
- Bridges: ~10 mm is reliable with cooling, 20-30 mm is possible with tuning but sags (assumed). Cantilevered flat arms count as spans.
- Support-free tricks: 45 deg chamfer under ledges; teardrop (horizontal holes), diamond (smaller), pointed-arch ceilings; split the part along a plane so each half has a flat face on the bed; add a sacrificial 0.2-0.3 mm bridge layer inside a hole's top; use sloped (not horizontal) shelves; print the lid separately upside-down.
- Supports leave scars: keep supported faces non-functional, and prefer support from the bed only.

## 3. Walls, features, holes, clearances
- Wall >= 2 x nozzle for strength; 0.8 mm printable, 1.2 mm recommended. https://www.cadcrowd.com/blog/design-for-3d-printing-dfam-rules-for-fdm-sla-and-sls-parts-that-actually-work/
- Smallest features: pins >= 2 mm diameter for strength; text emboss/deboss >= 0.6 mm deep, strokes >= 0.8 mm.
- Holes: min ~2 mm; compensation 2-4 % (grabcad guideline: 5 mm -> 5.3 mm). https://grabcad.com/tutorials/3d-printing-design-guidelines Vertical holes come out closest to size; horizontal ones sag.
- Fit classes (0.4 mm nozzle, tuned printer, assumed): press 0 to +0.1 mm; snug slip +0.15; free slip +0.25-0.3 per side; hinge/rotating +0.3-0.4; print-in-place clearance >= 0.4 (0.3 min, fuses if flow is high). Moving-joint 0.2 mm worked in lab tests. https://fab.cba.mit.edu/classes/863.20/CBA/people/group/reports/3d.html
- Linear shrinkage after cooling (assumed typical): PLA 0.2-0.3 %, PETG 0.3-0.5 %, ABS/ASA 0.7-0.9 %, PA 1.5 %: scale large ABS parts or accept.
- Bottom edges: chamfer 0.4-0.6 mm on the bed-side perimeter to hide elephant foot; fillet or chamfer top edges for appearance, fillets on internal corners (>= 1 mm) for strength.

## 4. Fasteners and joints
- Heat-set inserts: hole ~ insert OD - 0.1 to 0.3 mm (M3 short insert: 4.0-4.2 mm hole, depth = insert + 1 mm), boss wall >= 1.6-2 mm; insert along the build axis (vertical holes). Self-tapping screws into plastic: pilot ~0.8 x screw OD, boss OD >= 2.5 x screw.
- Captive hex nut pocket: across-flats + 0.2-0.3 mm, depth nut + 0.3 mm; bridge the pocket's top (sacrificial layer) if horizontal.
- Snap fits (cantilever hooks): length L >= 5-8 x thickness t; max allowable strain PLA ~1-2 %, PETG ~3-4 %, ABS 2-3 %, nylon 4-6 % (assumed, strain limit); deflection y = 0.67 eps L^2 / t; layers must run along the beam length (print it flat so the beam is in the XY plane); taper the beam 2:1 to spread strain; fillet the root >= 0.5 t. PLA is a poor snap material (brittle, creeps).
- Living hinge: PP/TPU/nylon only; PLA/PETG fatigue-crack. Hinge thickness 0.4-0.8 mm (1-2 layers of walls), length across, bend axis perpendicular to the layers' strong direction, print flat.
- Press-fit pins/bearings: bearing seat -0.05..+0.1 mm vs OD, ream critical bores; use shoulder not friction for axial loads.
- Threads: >= M6 coarse prints acceptable vertically with +0.2..0.3 mm clearance; smaller use inserts. Printed thread flanks fail by layer shear in tension.

- Assemblies (several solids in one Compound) are analysed per solid: each part gets its own best orientation, and the print export lays them out on one bed. Touching solids are NOT merged (a merged mesh of touching parts is non-manifold and its supports meaningless). Design every part to print flat on its own face.

## 5. Warping and bed adhesion
- Warping comes from differential shrinkage: large flat first layers, sharp corners, thick tall parts, drafts. ABS/ASA/PA > PETG > PLA. Mitigations: heated bed + enclosure, brim 5-8 mm, round corners r >= 3, avoid >150 mm flat faces on the bed, reduce chamber draft (assumed). Oresme's `warp_risk` is a heuristic and is labelled assumed.
- Bed contact < ~25 mm2 or a tall thin part on a tiny base will topple or detach: add a brim/pad or choose another orientation.
- First layer: put the largest, flattest face down; avoid curved bottoms.

## 6. Material choice (assumed typical datasheet-level behavior)
| Material | Use | Notes |
|---|---|---|
| PLA | prototypes, rigid indoor parts, jigs | easiest; brittle; softens ~55-60 C; creeps under sustained load; no snap fits |
| PETG | functional parts, mild outdoor/chemicals | tougher, more layer adhesion, strings, sags on bridges; ~75 C |
| ABS | heat (~95 C), sanding/acetone smoothing | needs enclosure; warps; fumes |
| ASA | outdoor/UV, ABS-like | enclosure; ~95 C |
| Nylon (PA12/PA6/CF) | wear, hinges, gears, fatigue | dry filament, warps strongly, absorbs water (dimensions change) |
| TPU | gaskets, grips, bumpers, living hinges | 95A: slow, direct drive; linear FEA is NOT valid; min walls 1.2+ mm |
| Resin (SLA) | fine detail, smooth surface | brittle, UV-aging; hollow + drain; wash/cure; walls >= 0.8-1 mm |

## 7. Settings that go with the design (assumed)
- Layer height 0.12-0.28 mm for 0.4 mm nozzle (50-75 % of nozzle); thinner layers improve Z strength and curves, cost time.
- Structural: 4+ walls, 30-50 % gyroid/cubic infill, 5 top/bottom layers. Cosmetic: 2-3 walls, 10-15 %.
- Speeds/temps: see tools/print_profiles/*.ini (PLA 210/60 C, PETG 240/80, ABS 245/100). These are starting points, not tuned.

## 8. What Oresme measures vs assumes
- Measured from the mesh (calculated): watertightness, overhang area/fraction, bridge span, bed contact, thin walls/gaps, min hole, orientation ranking.
- Real slicer (simulated): PrusaSlicer print time, filament length/mass, layers, support share.
- Assumed: warp risk, hole/shrink compensation, strength vs orientation, no-slicer time/filament estimates, recommended settings.

## 7. Printable robot hands/arms and print-in-place mechanisms (Oresme print1 lessons)
- Build ONE assembly (a Compound of separate solids: palm, every phalanx, pins, servo bodies, shells), not one project per subsystem; fits and clearances are only checkable when the parts share a model.
- Moving joint gaps: 0.3-0.4 mm radial, >= 0.3 mm axial; a gap of 0.02-0.28 mm between parts WELDS in print (print_check reports it as the fuse zone). Touching (0 mm) parts are fine only if bolted/mated.
- Joint pin: separate 2-3 mm filament/steel pin, hole = pin + 0.2-0.3; axis in the print plane has a teardrop hole; pins lie flat on the bed.
- Fingers: 3 phalanges (thumb 2 + rotation), tendon channel on the palm side with a pulley radius >= 4 mm and fillets (printed channel friction is the main loss), elastic return on the back, tendon anchor with a knot pocket. A 5-finger tendon hand needs 5 spools or 3 coupled spools in the forearm.
- Servo pockets: body + 0.3 mm, ears resting on a shelf, 4 M2/M3 holes (clearance d+0.3, or boss for heat-set inserts), cable exit; model the servo as a solid (standard_parts) so mass/COM and interference are real.
- Support-free printing: split parts along the joint axis so each half has a flat face on the bed; replace horizontal bores with teardrops; keep bridges <= 10 mm.
- Print-in-place: 45 deg chamfers on all axle heads and gear sides, cone/mushroom axle retention, never bevel gears; print a clearance coupon (0.25/0.3/0.35/0.4/0.5) first.
- Integration: link names, joint origins in mm and the tip frame follow lab/projects/humanoid/robot.json (joints: shoulder_yaw, shoulder_pitch, elbow_pitch, wrist_pitch; hand link at the wrist origin; tip in hand frame); give mass (g) and COM per link.
