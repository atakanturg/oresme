# Design for manufacturing: CNC, sheet metal, injection moulding, casting - Oresme knowledge pack

Confidence: numbers are widely repeated shop and vendor rules of thumb (Hubs/Protolabs/Xometry-style guides, press-brake and moulding handbooks), not standards. Anything marked (assumed) is our own judgement. Ask the actual shop: capability varies by 2x. Tools in `src/oresme/tools/mfg.py` measure the geometry-derived items; time/cost and K-factor lengths are labelled assumed.

<!-- agent-rules:cnc -->
KEY RULES FOR CNC-MACHINED PARTS (3-axis; verify with mfg_check, never estimate):
- Every surface must be visible from one of the six axis directions (+-X/Y/Z); anything else is an undercut (T-slot cutter, EDM or redesign). Aim for <= 2-3 setups; put critical, mutually-toleranced features in one setup.
- Internal vertical corners cannot be sharp: radius >= cutter radius (use the spec cutter), better >= 1/3 of the pocket depth and ~30 % larger than the tool radius so the tool does not dwell. Floor fillets need a bull-nose; prefer a sharp floor edge or a small chamfer.
- Pocket depth <= 4 x narrow width (tool reach, chatter, chips). Holes: drill depth <= 4-5 x D standard (10 x D special); blind holes need the cone (118 deg) and thread length <= 1.5-2 x D engaged; tap-drill sizes M3 2.5, M4 3.3, M5 4.2, M6 5.0, M8 6.8; clearance M3 3.4, M4 4.5, M5 5.5, M6 6.6, M8 9.0.
- Walls >= 0.8 mm metal (1.5 mm plastic), tall thin walls need height <= 8 x thickness; floors the same. Leave 1-2 mm stock to deburr; add chamfers 0.3-0.5 mm on edges rather than tiny fillets.
- Default tolerance ISO 2768-m (+-0.1 mm); tighter only on declared fits (each step down roughly doubles cost). Anodize adds ~ 5-25 um per surface (hard anodize grows ~ half the coating), so mask or oversize threads and bores.
<!-- /agent-rules:cnc -->

<!-- agent-rules:sheet_metal -->
KEY RULES FOR SHEET-METAL PARTS (laser/punch + press brake; verify with mfg_check / flat_pattern):
- One constant thickness (stock gauges 0.8, 1.0, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6 mm); model the part as a real sheet: bends are cylinders of inside radius r and outside r + t, flats between them. The flat length is flats + sum(angle x (r + K t)); K ~ 0.33 (r < t), 0.40 (1-3 t), 0.50 (> 3 t) is assumed until the supplier gives one.
- Inside bend radius >= material minimum x t (typical: mild steel 0.5-1, 304 1, 5052 1, 6061-T6 3, 7075 6; bend across the grain). Use ONE radius for all bends (one tool), ideally = t.
- Holes/slots: edge to sheet edge >= 1.5-2 t, edge to bend tangent line >= 2 t (+ r), hole diameter >= t (>= 1.5 t for laser quality), slot width >= t. Hole spacing >= 2 t.
- End flange (tangent line to edge) >= 3-4 t; bend relief (notch width >= t, depth >= r + t) wherever a bend meets a flat of different width; distance between two bends >= 4 t on the same side.
- Hems/closed bends, countersinks and embosses need special tooling; avoid. Laser tolerance ~ +-0.1-0.2 mm, bend angle +-1 deg, bend position +-0.2-0.3 mm. Powder coat adds 0.05-0.1 mm per face; zinc plating ~ 5-15 um.
<!-- /agent-rules:sheet_metal -->

<!-- agent-rules:injection_mold -->
KEY RULES FOR INJECTION-MOULDED PARTS (verify with mfg_check; no flow simulation):
- Decide the pull direction first and keep every face pullable: no undercuts for a 2-part tool (side-actions, lifters and unscrewing cores add cost; snap hooks via a through-window beneath the hook). Parting line on an edge/flat, not across a cosmetic face.
- Draft >= 1 deg on every face parallel to the pull (0.5 deg is the floor; 1.5-3 deg for textured faces, +1 deg per 0.025 mm texture depth; deeper cores more).
- Uniform wall (variation <= 25 % of nominal, ratio max/min <= 2); typical ABS/PC 1.5-3 mm, PP/PE 1-3, PA 1-2.5. Transition thick-to-thin gradually (3:1 taper). Thick sections give sink, voids, warp and long cooling.
- Ribs: thickness 0.5-0.6 x wall, height <= 3 x wall, draft >= 0.5 deg, root fillet ~ 0.25-0.5 x wall, spaced >= 2-3 x wall. Bosses: OD ~ 2-2.5 x screw/insert, wall ~ 0.6 x nominal, connect to walls with ribs, core out thick bosses. Fillet every inside corner (>= 0.5 x wall) and outside corner (inside + wall).
- Gate location, weld lines, shrinkage (ABS 0.4-0.7 %, PP 1-2 %, PA 0.7-2 %, glass-filled less) and cooling are NOT checked by the tool: leave gate/ejector pad areas flat and non-cosmetic and state the shrinkage allowance to the toolmaker.
<!-- /agent-rules:injection_mold -->

<!-- agent-rules:cast -->
KEY RULES FOR CAST PARTS (sand, investment, die; verify with mfg_check):
- Pull direction and parting line first; undercuts need loose cores (cost). Draft: sand 1-3 deg, investment 0.5-1, die cast 1-2 deg (inside walls more).
- Keep sections uniform and as thin as the process allows (sand >= 3-5 mm, investment >= 1.5-2, aluminium die >= 1.5-2.5 mm); thick junctions create hot spots/shrinkage porosity: core them out or blend ribs with generous radii (>= 1/2 to 1 x wall), no sharp inside corners.
- Machining stock on cast faces 1.5-3 mm (sand), 0.5-1 mm (die); keep machined surfaces on one side of the parting line. Typical tolerances: sand +-0.5-1 %, die +-0.1-0.25 mm on small dimensions.
<!-- /agent-rules:cast -->

## 1. Tolerances by process (typical, achievable; assumed)
- CNC milling/turning: +-0.1 mm standard (ISO 2768-m), +-0.025 mm precision, surface 1.6-3.2 um Ra. Holes: drilled H11-H12, reamed H7, bored H6-H7.
- Laser-cut sheet +-0.1-0.2 mm; punched +-0.1; bent positions +-0.2-0.3 mm, angle +-1 deg; added tolerance per bend stack.
- Injection moulding: commercial +-0.1-0.3 mm per 25 mm (ISO 20457 / DIN 16742 TG5-TG7); tight (TG3-4) costs tool time and process control.
- Casting: sand CT 8-10 (+-0.5-1.5 mm), investment CT 5-7, die CT 4-6 (ISO 8062).

## 2. Material removal and CNC time (assumed model used by mfg.py)
Roughing MRR (cm3/min, end mill, mid-size machine): aluminium 10-20, brass 8-12, mild steel 3-6, stainless 2-3, titanium ~1. Finishing runs ~2 cm2/min of surface. Add 15-30 min per setup (fixture, probing). Cost = machine time x rate (USD 40-90/h) + stock (bounding box + 2-3 mm margin) + finishing. The mfg tool output is an order-of-magnitude estimate, never a quote.

## 3. Threads, holes and deburring
- Tapped holes: thread depth 1.5-2 x D in steel/aluminium (2-3 x D in plastics/soft metals), drill 1-2 pitches deeper than the thread; M3 or smaller in thin sheet: use PEM inserts/extruded holes. Helicoil/thread inserts for aluminium that sees repeated assembly.
- Fits: ISO 273 medium clearance for bolts, H7 for pins and bearings seats; deburr all edges (break 0.2-0.5 mm); specify chamfer rather than "sharp edges removed" if the part is handled.
- Cross-holes intersecting a deep bore leave burrs: avoid or chamfer; blind-hole bottoms are conical; leave 3-4 pitches of undrilled depth for tapping.

## 4. Sheet gauges and bend data
- Metric stock (mm): 0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0. US gauge 20 ~ 0.91 mm (steel 0.9), 18 ~ 1.2, 16 ~ 1.5, 14 ~ 1.9, 12 ~ 2.7, 11 ~ 3.0 (steel gauges; aluminium gauges differ).
- Die V-opening ~ 6-8 x t (8-12 x t above 6 mm); minimum flange ~ 0.7 x V/2; air-bend inside radius ~ 0.16 x V. Springback: soft steel 1-2 deg, stainless/aluminium 2-5 deg, higher with large radius.
- Grain: bends parallel to the rolling direction crack first; harder tempers (6061-T6, 7075-T6, spring steel) need larger radii or annealed/T4 stock.

## 5. Mould design and finishing allowances
- Shrinkage allowance depends on material and wall (see the injection_mold block); knit lines at holes and behind cores, vent to avoid burns; ejector pins on ribs/bosses not cosmetic faces; undercut features near the parting line can be shut off with slides.
- Surface finish SPI A-1..D-3 (polish -> textured): finish sets minimum draft. Texture roughly +1 deg draft per 0.025 mm depth.
- Finishing: anodize (type II ~ 10-25 um, half grows outward; type III hard ~ 25-50 um), powder coat 50-100 um, zinc plate 5-15 um, passivation negligible. Mask or oversize critical bores/threads accordingly; sharp edges hold less coating and chip.

## 6. Checks the tools implement (mfg.py) and what they do not
Implemented: tool-access by ray visibility along +-X/Y/Z, greedy setup count, min internal radius (cylindrical fillets and sharp edges open to a setup axis), pocket depth:width, drill depth:diameter, tap-drill recognition, sheet thickness/bend/hole-distance checks, flat pattern for cylindrical-bend sheets (K-factor assumed unless the spec gives one), pull-direction search with undercut clusters, draft per face, wall ratio, heuristic rib:wall ratio.
Not implemented: tool/holder collision, toolpaths, five-axis access, bend relief and corner checks beyond flange length, hems and forming, gate/flow/warp/shrinkage, casting solidification. Treat their absence as unknown, not as pass.
