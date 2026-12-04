# Blind-baseline candidates (professional, openly licensed hardware)

STATUS: web search (standard mode) could NOT confirm exact license text or file availability for most items. The license column is the license I believe applies; "VERIFY" means the license file in the named repo must be read verbatim before adoption. Per the skeptic rule, anything still unclear after verification is dropped. No design files were downloaded.

Confirmed by search: NASA 3D Resources states assets are "free to download and use ... without copyright" (see https://github.com/nasa/NASA-3D-Resources, usage doc: NASA Images and Media Usage Guidelines); STEP availability unconfirmed. Prusa OpenSCAD sources carry GPLv3 header (RepRap wiki); STEP for MK3S+ parts partly missing. Adafruit Feather RP2040 license NOT confirmed by search. Raspberry Pi Pico files: no license confirmed, CC BY-ND recalled (no-derivatives, dropped). Search found KiCad demos packaged as GPL-3.0-or-later (Arch package, not upstream).

Contamination: high = famous, likely memorised; low = obscure.

## Mechanical

| id | name | license (as believed) + URL | download | measurable | spec facts for brief | contamination |
|---|---|---|---|---|---|---|
| M1 | NASA-3D-Resources simple hardware items (e.g. brackets/fixtures; pick one with STEP) | "free to download and use, without copyright" (VERIFY per-item; NASA Media Usage Guidelines) https://github.com/nasa/NASA-3D-Resources | https://github.com/nasa/NASA-3D-Resources (STEP presence VERIFY) | mass, bbox, volume, hole pattern | published dimensions in item page | low |
| M2 | Voron 2.4 / Trident printed brackets (e.g. toolhead mount, Z belt tensioner) | GPL-3.0 (VERIFY) https://github.com/VoronDesign/Voron-2 | https://github.com/VoronDesign/Voron-2 (STL; STEP in some dirs) | bbox, volume, hole pattern, wall thickness, printability | fastener sizes (M3), mounting pitch from BOM/manual | medium |
| M3 | Prusa MK3S+ printed parts (e.g. extruder body, fan shroud) | GPLv3 for OpenSCAD sources (VERIFY hardware repo license) https://github.com/prusa3d/Original-Prusa-i3 | https://help.prusa3d.com/article/printable-parts-for-original-prusa_1824 ; Printables STEP remix license unknown, avoid | volume, bbox, bolt pattern, stiffness (FEA) | NEMA17 31mm hole pitch, 3-4mm filament | high |
| M4 | E3D v6 heatsink / hotend parts | CC-BY-SA (VERIFY) https://github.com/e3d-online/E3D-v6 | same repo (STEP VERIFY) | mass, bbox, thermal surface area, fin count | 30mm fan, M6 thread, 1.75mm filament | medium |
| M5 | OpenFlexure Microscope stage / optics body | CERN-OHL-S 2.0 or CC-BY-SA (VERIFY) https://gitlab.com/openflexure/openflexure-microscope | same (OpenSCAD source, STL release) | bbox, volume, travel, flexure stiffness | published travel (~12mm), pitch, lens spec | low |
| M6 | NASA/JPL Open Source Rover chassis part (rocker/bogie bracket) | Apache-2.0 (VERIFY) https://github.com/nasa-jpl/open-source-rover | same (CAD links, STEP/Onshape VERIFY) | mass, bbox, hole pattern, stiffness | tube sizes, wheel load in build docs | low |
| M7 | FreeCAD-library standard parts (brackets, profiles, spacers) | CC0 / CC-BY per file (VERIFY per part) https://github.com/FreeCAD/FreeCAD-library | same (FCStd) | mass, bbox, hole pattern | standard dims (ISO/DIN catalog) | medium |
| M8 | Raspberry Pi / Arduino-style enclosure from KiCad-community or Adafruit mechanical repos | CC-BY-SA (VERIFY per repo) e.g. https://github.com/adafruit | per repo (STEP/STL) | internal volume, bbox, mount-hole pattern, wall thickness | board dimensions and mount holes from public mechanical drawing | low |

## Electronics

| id | name | license (as believed) + URL | download | measurable | spec facts for brief | contamination |
|---|---|---|---|---|---|---|
| E1 | KiCad demo: "pic_programmer" / "video" / "sonde xilinx" | GPL-3.0-or-later per Arch package; upstream VERIFY https://gitlab.com/kicad/code/kicad (demos dir) | https://gitlab.com/kicad/code/kicad/-/tree/master/demos | ERC/DRC, part count, board area, layer count | function description in project text | medium |
| E2 | Arduino UNO Rev3 | CC-BY-SA 4.0 (VERIFY, Arduino site) https://docs.arduino.cc/hardware/uno-rev3 | Eagle files on same page (convert to KiCad) | board area, hole pattern, part count, net count | 68.6x53.4 mm, header pinout, ATmega328P, 5V/USB | high |
| E3 | Adafruit Feather-class board (e.g. Feather RP2040) | Eagle files on GitHub, license NOT confirmed (guide images CC-BY-SA); VERIFY or DROP https://learn.adafruit.com/accessing-and-using-adafruit-pcb-design-files | https://github.com/adafruit | area, part count, DRC, outline | Feather spec 50.8x22.8 mm, pinout in guide | medium |
| E4 | SparkFun breakout (e.g. qwiic sensor, ESP32 Thing) | CC-BY-SA 4.0 (VERIFY per repo) https://github.com/sparkfun | per repo (Eagle) | area, part count, DRC | I2C Qwiic connector, pinout, datasheet | medium |
| E5 | TinyFPGA BX | CC-BY-SA 4.0 / CERN-OHL (VERIFY) https://github.com/tinyfpga/TinyFPGA-BX | same (KiCad) | area, part count, DRC/ERC (native KiCad) | 18x36 mm, 16 pin per side, 3.3V, USB | low |
| E6 | HackRF One | GPL-2.0 (VERIFY) https://github.com/greatscottgadgets/hackrf | hardware/hackrf-one (KiCad) | layer count, area, part count, DRC | 1 MHz-6 GHz, 20 Msps, 4-layer, power budget | medium |
| E7 | Glasgow Interface Explorer | 0BSD (VERIFY) https://github.com/GlasgowEmbedded/glasgow | hardware/boards (KiCad) | area, parts, DRC, 8-pin port count | 8 I/O, 1.8-5V, FPGA iCE40 | low |
| E8 | Olimex OLinuXino / ESP32 dev board | CC-BY-SA 3.0 or OSHW (VERIFY) https://github.com/OLIMEX | per repo (Eagle/KiCad) | area, parts, DRC | pinout/outline from datasheet | low |

## Suggested first round
E5 (small native KiCad, low contamination), M5 or M2 (mechanical, specific), M1 (simple NASA part), E1 (known-good ERC/DRC baseline). Priority action: read each license file verbatim and drop failures.
