# ASSEMBLY.md - planetary_gearbox

Derived by disassembly path planning (straight-line translations, boolean interference sampled along the path). Assembly order = reverse of the removal order. Counts are calculated from geometry; time-like quantities are rule-of-thumb estimates.

## Summary

| metric | value |
|---|---|
| parts | 31 |
| trapped parts (no collision-free straight removal) | 9 |
| assembly steps (insertions + fastener tightenings, estimate) | 31 |
| orientation changes (insertion direction changes) | 1 |
| fastener types / count | 2 / 9 |
| distinct tools | 2 (bearing press / arbor, hex key 3 mm) |
| subassembly (group) moves | 0 |
| insertions against gravity (not -z) | 16 |

## Trapped parts

These cannot leave the assembly by any straight translation even when everything else that is removable has been removed (possible causes: captured by a neighbour, a missing split in the design, or a motion that needs rotation/screwing):

- **carrier_screw_1**: +z blocked by output_cover; -z blocked by carrier_front_output; +x blocked by ring_gear, carrier_front_output; -x blocked by ring_gear, carrier_front_output, planet_2; +y blocked by ring_gear, carrier_front_output; -y blocked by ring_gear, carrier_front_output, carrier_screw_3
- **carrier_screw_2**: +z blocked by output_cover; -z blocked by carrier_front_output; +x blocked by ring_gear, carrier_front_output; -x blocked by ring_gear, carrier_front_output; +y blocked by ring_gear, carrier_front_output; -y blocked by ring_gear, carrier_front_output
- **carrier_screw_3**: +z blocked by output_cover; -z blocked by carrier_front_output; +x blocked by ring_gear, carrier_front_output; -x blocked by ring_gear, carrier_front_output, planet_3; +y blocked by ring_gear, carrier_front_output, carrier_screw_1; -y blocked by ring_gear, carrier_front_output
- **carrier_front_output**: +z blocked by output_cover, carrier_screw_1, carrier_screw_2, carrier_screw_3, output_bearing_6005; -z blocked by output_cover, planet_2, planet_3, output_bearing_6005; +x blocked by ring_gear, output_cover, carrier_screw_1, carrier_screw_2, carrier_screw_3, output_bearing_6005; -x blocked by ring_gear, output_cover, carrier_screw_1, carrier_screw_2, carrier_screw_3, output_bearing_6005; +y blocked by ring_gear, output_cover, carrier_screw_1, carrier_screw_2, carrier_screw_3, output_bearing_6005; -y blocked by ring_gear, output_cover, carrier_screw_1, carrier_screw_2, carrier_screw_3, output_bearing_6005
- **output_cover**: +z blocked by carrier_front_output, output_bearing_6005; -z blocked by ring_gear, carrier_front_output, carrier_screw_1, planet_2, carrier_screw_2, planet_3, carrier_screw_3; +x blocked by carrier_front_output, output_bearing_6005; -x blocked by carrier_front_output, output_bearing_6005; +y blocked by carrier_front_output, output_bearing_6005; -y blocked by carrier_front_output, output_bearing_6005
- **output_bearing_6005**: +z blocked by carrier_front_output; -z blocked by output_cover, carrier_front_output, planet_2, planet_3; +x blocked by output_cover, carrier_front_output; -x blocked by output_cover, carrier_front_output; +y blocked by output_cover, carrier_front_output; -y blocked by output_cover, carrier_front_output
- **ring_gear**: +z blocked by output_cover, planet_2, planet_3; -z blocked by planet_2, planet_3; +x blocked by carrier_front_output, carrier_screw_1, planet_2, carrier_screw_2, planet_3, carrier_screw_3; -x blocked by carrier_front_output, carrier_screw_1, planet_2, carrier_screw_2, planet_3, carrier_screw_3; +y blocked by carrier_front_output, carrier_screw_1, planet_2, carrier_screw_2, planet_3, carrier_screw_3; -y blocked by carrier_front_output, carrier_screw_1, planet_2, carrier_screw_2, planet_3, carrier_screw_3
- **planet_2**: +z blocked by ring_gear, output_cover, carrier_front_output, output_bearing_6005; -z blocked by ring_gear; +x blocked by ring_gear, carrier_screw_1; -x blocked by ring_gear; +y blocked by ring_gear; -y blocked by ring_gear, planet_3
- **planet_3**: +z blocked by ring_gear, output_cover, carrier_front_output, output_bearing_6005; -z blocked by ring_gear; +x blocked by ring_gear, carrier_screw_3; -x blocked by ring_gear; +y blocked by ring_gear, planet_2; -y blocked by ring_gear

## Assembly sequence

| # | part(s) | insert along | travel (mm) | tool | notes |
|---|---|---|---|---|---|
| 1 | sun_gear | (0.0, 0.0, 1.0) | 21.0 | - | - |
| 2 | carrier_bearing_608 | (0.0, 0.0, 1.0) | 8.0 | bearing press / arbor | - |
| 3 | planet_3_bearing_b | (0.0, 0.0, 1.0) | 21.0 | bearing press / arbor | - |
| 4 | planet_3_bearing_a | (0.0, 0.0, 1.0) | 14.0 | bearing press / arbor | - |
| 5 | planet_2_bearing_b | (0.0, 0.0, 1.0) | 21.0 | bearing press / arbor | - |
| 6 | planet_2_bearing_a | (0.0, 0.0, 1.0) | 14.0 | bearing press / arbor | - |
| 7 | planet_1_bearing_b | (0.0, 0.0, 1.0) | 21.0 | bearing press / arbor | - |
| 8 | planet_1_bearing_a | (0.0, 0.0, 1.0) | 14.0 | bearing press / arbor | - |
| 9 | planet_1 | (0.0, 0.0, 1.0) | 21.0 | - | - |
| 10 | carrier_rear | (0.0, 0.0, 1.0) | 22.0 | - | - |
| 11 | planet_pin_3 | (0.0, 0.0, 1.0) | 26.0 | - | - |
| 12 | planet_pin_2 | (0.0, 0.0, 1.0) | 26.0 | - | - |
| 13 | planet_pin_1 | (0.0, 0.0, 1.0) | 26.0 | - | - |
| 14 | input_flange | (0.0, 0.0, 1.0) | 0.0 | - | - |
| 15 | input_bearing_608 | (0.0, 0.0, 1.0) | 7.0 | bearing press / arbor | - |
| 16 | input_shaft | (0.0, 0.0, 1.0) | 31.0 | - | - |
| 17 | housing_bolt_6 | (0.0, 0.0, -1.0) | 57.1 | hex key 3 mm | - |
| 18 | housing_bolt_5 | (0.0, 0.0, -1.0) | 57.1 | hex key 3 mm | - |
| 19 | housing_bolt_4 | (0.0, 0.0, -1.0) | 49.1 | hex key 3 mm | - |
| 20 | housing_bolt_3 | (0.0, 0.0, -1.0) | 57.1 | hex key 3 mm | - |
| 21 | housing_bolt_2 | (0.0, 0.0, -1.0) | 57.1 | hex key 3 mm | - |
| 22 | housing_bolt_1 | (0.0, 0.0, -1.0) | 49.1 | hex key 3 mm | - |

## Fasteners

| standard | qty | tool |
|---|---|---|
| ISO 4762 M4x14 | 3 | hex key 3 mm |
| ISO 4762 M4x45 | 6 | hex key 3 mm |

## Notes

- trapped parts mean the assembly as modelled cannot be built by straight-line moves; split the neighbouring part, add a service opening, or confirm that a non-linear motion is intended
