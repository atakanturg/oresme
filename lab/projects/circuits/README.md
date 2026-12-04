# Functional circuit task authoring outputs

Run the deterministic reference builder from the repository root:

```sh
.venv/bin/python lab/functional_circuits.py --write
```

It emits the current transmitter and H-bridge v2 briefs in `lab/tasks/`, editable DUT JSON and a machine-readable self-check report here, and comparison references under `lab/references/functional_circuits/`. The earlier H-bridge v1 task, reference, and outputs remain preserved. The self-check uses ElecBox's KiCad ERC, SPICE, catalogue ratings, and corner-analysis paths on each current reference and one deliberately wrong control; it stops if a reference fails or a negative control passes. `tests/test_functional_circuits.py` and `tests/test_hbridge_truth.py` exercise these checks.

## Transmitter

`tx-4-20ma-functional-v1` asks for a ground-referenced, three-wire loop sink. Its fixed fixture commands 1, 3, and 5 V into a 250 ohm nominal load, plus a 5 V/20 mA condition at 100 ohms. It gates 4/12/20 mA endpoints, 20 mA load variation and compliance, 1% resistor / 10% capacitor / 50% transistor-beta corners, ERC, connectivity, ratings, and KiCad DRC/routing metrics. The present PCB helper routes the merged fixture and DUT, including test-source and load footprints; therefore the DRC result is a harness check and does not validate a production PCB. The broken control changes the sense resistor to 470 ohms and must fail measured loop current.

Nominal reference observations: 4.150 mA at the 1 V command, 12.430 mA at 3 V, and 20.706 mA at 5 V; at 5 V/100 ohms, 20.710 mA. Collector voltage remains above 6.7 V over tolerance corners for the 250 ohm, 20 mA condition. The simulated generic op-amp/transistor and assumed rating catalogue do not prove loop stability, accuracy over real devices, thermal design, or field wiring safety.

## H-bridge

`drv8871-state-functional-v1` is the preserved initial 180 ohm fixture version. It remains available as historical task evidence.

`drv8871-state-functional-v2` fixes a 12 V supply, a 12 ohm / 10 mH winding fixture (about 1 A at steady full drive in this simplified model), and a 00 coast -> 10 forward -> 01 reverse -> 11 brake -> 00 coast logic sequence. Harness-owned `.measure` probes sample both outputs in the forward, reverse, and brake intervals. Gates require the datasheet output levels for forward/reverse/brake, supply voltage, ERC/connectivity, and simulated DUT ratings. Fixture load parts are excluded from candidate rating gates; they remain in the simulated circuit. The negative control swaps DUT logic pins and must fail directional checks. A 33 kOhm E24 ILIM resistor follows the datasheet's 15 kOhm minimum.

Version 2 reference measurements with the 12 ohm fixture: forward `(OUT1,OUT2)=(11.87,0.118) V`; reverse `(0.020,11.98) V`; brake `(0.042,-0.042) V`. The model truth table was corrected to the [TI DRV8871 datasheet Rev B, Table 1](https://www.ti.com/lit/ds/symlink/drv8871.pdf). The model does not represent current regulation, dead time, fault recovery, thermal behavior, sleep timing, or back-EMF; this is a behavioral circuit exercise, not a motor-driver validation.

Both tasks include KiCad footprints/symbols and ERC/connectivity checks. The shared pipeline can additionally run PCB layout/DRC, but these task briefs do not gate on routed-layout results. Do not report either task as physically proven.
