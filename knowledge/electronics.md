# Electronics design knowledge pack (for Oresme)
Scope: what an agent can act on with KiCad 10 (kicad-cli ERC/DRC) and ngspice. "UNSOURCED" = widely held practice, no URL fetched; treat as soft.

## 1. Professional flow (in order)
1. Requirements: rails, max/typ current per rail, I/O voltage levels, interfaces, environment, cost/fab class. Write them as testable numbers.
2. Architecture and part selection: pick parts from datasheet absolute-max and recommended-operating tables; confirm pin compatibility and package availability.
3. Power budget, then schematic by function block (power, MCU, I/O, protection), with named nets and the reference-design circuit from the datasheet.
4. Pre-layout design review (section 2) and SPICE of risky blocks (section 4). Run ERC; fix every error, justify every warning.
5. Footprints verified against the datasheet land pattern. Stackup and fab rules set first (section 3), then placement (connectors, power, decoupling), then routing, then DRC.

## 2. Pre-layout design-review checklist
- Power budget: sum worst-case (max) load per rail plus margin; regulator rating and thermal dissipation (Vin-Vout)*I for linears must fit the package. Margin factor UNSOURCED (use >=20%).
- Decoupling: one 100 nF ceramic per VDD/VSS pin pair; where a cap must sit on the other side, pin-to-cap trace <= 6 mm (0.25 in). https://onlinedocs.microchip.com/oxy/GUID-D6315DA4-4399-4D39-80F4-F1F66A173640-en-US-2/GUID-ADE90D4D-2E78-42F4-A206-D6E72CECC5CA.html
- Datasheet-specific: TI 1 uF + 100 nF low-ESR ceramic per AVCC/DVCC pin, "within a few millimetres". https://www.ti.com.cn/document-viewer/cn/lit/html/SLASEB7D/GUID-E6CBFC90-3658-420E-BEEC-F6E172F2DEED  (Datasheet value always overrides the generic 100 nF rule.)
- Pull-ups/downs: every open-drain output, I2C line (SDA/SCL), reset, boot-strap and enable pin has a defined level; no input floats. Values from the bus spec/datasheet.
- Reset and enable: reset pin has pull-up (or datasheet network) and a defined power-on state; EN pins tied or driven.
- Voltage levels: every driver VOH/VOL vs receiver VIH/VIL across the full supply range; no pin above its absolute max (VDD+0.3 V is the common datasheet limit, check each part). Add level shifters where rails differ.
- Protection: reverse-polarity, ESD/TVS on external connectors, series resistor or fuse on external inputs, flyback diode on inductive loads.
- Every IC power pin is connected to a net that is actually driven (PWR_FLAG on supply nets from connectors; ERC "power pin not driven" otherwise).

## 3. PCB rules with numeric thresholds
Fab capability (JLCPCB, 1 oz; use the target fab's page, these are not universal) https://jlcpcb.com/capabilities/pcb-capabilities :
- Min trace/space: 0.10/0.10 mm (4/4 mil) 2-layer; 0.09/0.09 mm multilayer.
- Via: min hole 0.15 mm, min diameter 0.25 mm (0.1/0.2 only for thin boards, extra cost). Source page contradicts itself on min drill (0.15 vs 0.1 mm "costly"); use 0.3 mm hole/0.6 mm pad for default vias (UNSOURCED, conservative).
- Annular ring (PTH): 2-layer recommended 0.25 mm, absolute min 0.18 mm; multilayer recommended 0.20 mm, min 0.15 mm.
- Copper to board edge >= 0.2 mm (0.4 mm for V-cut); via hole-to-hole 0.2 mm, pad hole-to-hole 0.45 mm; min NPTH 0.5 mm; silkscreen line >= 0.15 mm, silk-to-pad 0.15 mm. https://jlcpcb.com/capabilities/pcb-capabilities
Voltage clearance, IPC-2221 Table (bare board, mm) https://www.protoexpress.com/blog/ipc-2221-circuit-board-design :
| V between conductors | internal | external uncoated (<=3050 m) | external coated |
| 0-30 | 0.05 | 0.1 | 0.05 |
| 31-100 | 0.1 | 0.6 | 0.13 |
| 101-300 | 0.2 | 0.6 (101-150), 1.25 (151-300) | 0.4 |
| 301-500 | 0.25 | 2.5 | 0.8 |
| >500 | +0.025/V | +0.005/V | +0.00305/V |
Disagreement: Altium quotes 0.0025 mm/V above 500 V internal, a 10x conflict with ProtoExpress; one AllPCB article gives 1.25 mm at 101-250 V where ProtoExpress gives 0.6 mm at 101-150 V. Treat the table as bare-board minimum, take the larger value, and use IEC 60664/62368 creepage for mains. https://resources.altium.com/p/using-an-ipc-2221-calculator-for-high-voltage-design
Trace current (IPC-2221): I = k * dT^0.44 * A^0.725; I in A, dT in degC rise, A cross-section in mil^2 (width_mil * 1.378 mil per oz); k = 0.048 external, 0.024 internal. https://www.nextpcb.com/blog/pcb-trace-width-calculator-ipc-2221-guide
Check: external 2 A, dT=10 C, 1 oz is about 31 mil (0.79 mm); internal about 80 mil (2.0 mm). https://pcbsync.com/?p=34352
Disagreement: IPC-2152 (newer) typically permits ~1.5-2x the current of IPC-2221 at equal rise; 2221 is conservative and ignores adjacent planes. https://www.protoexpress.com/blog/how-to-optimize-your-pcb-trace-using-ipc-2152-standard/
Placement: decoupling cap trace to pin <= 6 mm, route supply through the cap to the pin (see section 2 Microchip URL).

## 4. Verification with simulation
- SPICE proves: DC operating point, bias/headroom, gain/bandwidth, transient behaviour of the modelled circuit, startup sequence, filter responses, nominal power dissipation.
- SPICE cannot prove: layout parasitics, EMC/ESD, thermal, real part tolerances/aging, model fidelity, firmware/timing on real silicon, manufacturing. Ideal sources/parts can give unphysical results (an ideal current source charging a cap to kV) and SPICE has no error sources unless you add them. https://www.electronicdesign.com/analog/spice-tool-all-seasons
- Variation: corners (2^n for n variables) explode and miss interior failures; for analog, Monte Carlo is preferred to four-corner sets; RNG Gaussians may be hard-cut at +/-3 sigma. https://www.allaboutcircuits.com/textbook/designing-analog-chips/simulation/simulating-device-and-process-variation-in-spice/
- Practice: worst-case with .step/.param over resistor tolerance (e.g. +/-1%, +/-5% extremes), supply min/max, temperature; Monte Carlo for spread. Confirm ngspice syntax for agauss/.step against your installed version's manual (not verified from the manual here). https://ngspice.sourceforge.io/docs.html
- Common mistakes: no ground node 0; floating nodes; missing source impedance/loads; too-ideal parts; coarse transient step; hiding a bad circuit with convergence options; asserting nothing (use .meas pass/fail).

## 5. Beginner/LLM schematic failure modes
Wrong or invented pinouts (symbol pin numbers not matching datasheet); footprint/package mismatch (SOIC-8 vs MSOP-8, pin 1 orientation, 0.1" vs fine pitch); missing PWR_FLAG / undriven power nets; floating inputs and enable pins; unconnected-but-needed pins marked no-connect; nets differing only by case or typo; 5 V signal into 3.3 V pin; missing pull-ups on I2C/open-drain; wrong cap voltage rating or polarity; regulator without required input/output caps; two outputs driving one net; reversed diode/LED; units (u vs m, 10k vs 10K ohm) errors; references duplicated. ERC reports conflicting labels and unconnected pins, and no-connect flags suppress intended-open pins. https://docs.kicad.org/10.0/en/eeschema/eeschema.html

## 6. Bring-up and test plan
1. Visual inspection for bridges and orientation; verify the BOM against the board.
2. Rail-to-ground resistance with a multimeter before power (pull-ups/dividers lower the reading legitimately). https://resources.altium.com/p/expert-tips-safely-powering-your-new-pcb-first-time
3. First power from a current-limited bench supply (RF guide: 50-100 mA or design-appropriate limit), ramp slowly in constant-voltage mode, verify supply output with a meter. https://rfessentials.com/rf-knowledge-base/what-is-the-recommended-procedure-for-bringing-up-a-new-rf-pcb-for-the-first-tim/ ; https://www.bytesnap.com/news-blog/circuit-board-bring-up-issues/
4. Measure each rail against design value (tolerance from datasheet), then current draw: too high suggests short/polarity/damaged IC, too low suggests no start. 
5. Bring up block by block: clocks/reset, programming interface, then peripherals; compare against SPICE predictions. Sources disagree on powering a bare/passive-only board first; do it when rails are high-risk. https://resources.pcb.cadence.com/blog/the-definitive-guide-to-pcb-bring-up

## CHECKS WE SHOULD IMPLEMENT
1. ERC clean: `kicad-cli sch erc --format json --severity-all`; zero errors; every warning listed with justification. (https://docs.kicad.org/10.0/en/eeschema/eeschema.html)
2. DRC clean: `kicad-cli pcb drc --format json --severity-all --schematic-parity`; zero violations and zero unconnected/parity mismatches. (same KiCad docs)
3. Fab rule profile: set DRC min track/clearance >= 0.10 mm (0.09 multilayer), via drill >= 0.15 / dia >= 0.25 mm, annular ring >= 0.18 mm (2-layer) / 0.15 (multi), edge clearance >= 0.2 mm, hole-to-hole >= 0.2 mm; parse .kicad_pcb/.kicad_dru. (https://jlcpcb.com/capabilities/pcb-capabilities)
4. Power-net driver check: every net with a power-input pin has a power-output pin or PWR_FLAG (parse ERC JSON "power_pin_not_driven"). (KiCad docs)
5. Floating input scan: from the netlist (`kicad-cli sch export netlist`), flag any input/enable/reset pin on a net with a single node. (KiCad docs)
6. Decoupling coverage: python on .kicad_pcb; each IC VDD pin has a cap on the same net with pad-to-pin distance <= 6 mm (<= datasheet "few mm" if specified). (https://onlinedocs.microchip.com/oxy/GUID-D6315DA4-4399-4D39-80F4-F1F66A173640-en-US-2/GUID-ADE90D4D-2E78-42F4-A206-D6E72CECC5CA.html)
7. Current capacity: per net, I_max from spec; compute required width from I = k*dT^0.44*A^0.725 (k=0.048 ext/0.024 int, dT=10 C default); fail if min segment width (and via count) is below it. (https://www.nextpcb.com/blog/pcb-trace-width-calculator-ipc-2221-guide)
8. Voltage clearance: per net class, set DRC clearance from the IPC-2221 table above using max voltage between nets; fail below it (take the larger when sources disagree). (https://www.protoexpress.com/blog/ipc-2221-circuit-board-design)
9. Footprint/pin sanity: for each symbol, compare pad count/names against footprint pads, and assert pin1 and package string match the BOM part (fail on mismatch). (KiCad docs; datasheet land pattern)
10. Voltage-level compatibility: annotate pin domain voltages in a python table; fail if driver VOH < receiver VIH or any pin above its absolute max. (datasheet-driven, UNSOURCED thresholds)
11. SPICE assertions: ngspice batch (`ngspice -b`) with `.meas` pass/fail for each rail/gain/timing spec; fail if any .meas is missing, NaN, or the run reports no convergence. (https://ngspice.sourceforge.io/docs.html)
12. Worst-case/Monte Carlo: sweep tolerances and supply extremes with .step / repeated runs (e.g. N>=100 random runs, UNSOURCED); require all .meas to pass at all extremes; report spread. (https://www.allaboutcircuits.com/textbook/designing-analog-chips/simulation/simulating-device-and-process-variation-in-spice/)

## 7. Advanced working circuits (circ1 lab findings; library-typical, UNVERIFIED against datasheets)
- A free-form bench is written by the design agent: refuse claims that cannot fail (constant `.meas ... param 12`, readback of a supply or an ideal test current source). Mark bench-only parts (`"bench": true`): they are simulated but not on the PCB, BOM or rating gates.
- Put the real load in the bench: motor = R + L + back-EMF that collapses at stall; battery = OCV(SoC)+ESR (dynamic SoC for a charge curve); thermocouple = NIST type-K polynomial with the cold junction at the circuit temperature (`.temp`).
- Hand-calculation cross-check (xcheck) must use YOUR parts (R1, C1, L1 ...): buck ripple dI=(Vin-Vout)D/(L fsw), RC corner 1/(2 pi R C), 555 f=1.44/((R1+2R2)C), shunt amp V=G*R*I, UVLO trip = Vref*(Rtop+Rbot)/Rbot, charger Icc=1000/RPROG.
- Comparator cutoffs need hysteresis larger than the supply recovery when the load is released (IR drop), or the load chatters; found in the 2S pack UVLO reference.
- Power traces: size from SIMULATED branch currents (IPC-2221); high current may need 2 oz / larger rise (declare in probes.pcb) and a neck-down near pads; a 28 mm board cannot hold 3 mm traces for 5 A on 2.54 mm headers.
- Stacked symbol pins (DRV8871 GND/PGND/PAD) are one electrical pin in KiCad; a shunt cannot be put in the IC ground return of such a symbol: sense on the supply side instead.
- Never connect an IC to a rail above its abs-max (BME280 3.6 V; USBLC6 5.25 V stand-off); level-shift or pick another part. Pulsed FET currents (capacitor dumped through a 2N7002) are judged against a pulsed rating, sustained currents against the continuous one.
- Not provable by simulation: EMC and switching-edge ringing, real part tolerances/lots, thermal runaway, layout parasitics of the commutation loop, firmware timing, PD negotiation, battery safety (certification), E-stop functional-safety integrity (this is a concept circuit, not ISO 13849).
