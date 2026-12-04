## 4. What simulation cannot prove

### Printed parts
| Residual risk | Why the tools cannot see it | Physical test that closes it |
|---|---|---|
| Layer-adhesion (Z) failure, brittle | Knock-down is one assumed number; real value depends on temperature, cooling, layer height, moisture, printer | Print 5 tensile or 3-point-bend coupons in the SAME orientation, material, printer and settings as the part; load until failure; use the mean minus 3 sigma |
| Infill / perimeter reality | FEA assumes solid | Print the actual part (or a section) at the planned infill and proof-load it to 1.5x design load; measure deflection against FEA |
| Creep, relaxation, thermal softening | Not modelled | Hold design load at worst-case temperature for 100+ h (or 24 h at an elevated temperature) and measure permanent set; PLA near 50 C fails regardless |
| Moisture (nylon, PETG, PLA), UV, chemicals | Not modelled | Condition samples (humidity/temperature/UV) before the coupon test |
| Stress concentrations at screw holes, snap fits, clamped edges | Singular peaks are mesh-dependent; no contact or bolt preload in FEA | Torque the real fasteners and proof-load; check for crushing or cracking at the bosses |
| Fatigue and impact | Static linear analysis only | Cycle test at design load (>= 10^5 cycles) and a drop test |
| Dimensional accuracy, warp, elephant foot | Heuristic warp score | Measure first articles with calipers; test-fit the mating parts |

### Actuators and robots
| Residual risk | Physical test |
|---|---|
| Datasheet stall/peak values are not continuous torque; clone servos differ (SG90 1.2 vs 1.8 kgf cm) | Measure stall torque with a lever and a scale on YOUR unit at YOUR supply voltage; run the duty cycle for 30 min and read case temperature |
| Winding and driver temperature, supply sag, back-EMF | Thermocouple on the motor and driver under the worst duty cycle; log bus voltage under load steps |
| Backlash, compliance, resonance, controller tuning | Step and sine tests on the assembled joint; measure settling and overshoot |
| Gearbox/gear wear, bearing life | Run-in test at rated load; inspect |

### Circuits
| Residual risk | Physical test |
|---|---|
| Component tolerance, temperature drift (e.g. LM317 Vref +-4%, 555 frequency, electrolytic ESR) | Build two units, measure the key node under temperature extremes (freezer / hot-air) |
| Behavioural IC models are not the real silicon (dropout, PSRR, stability, startup, latch-up) | Bench test on the real part with a load step and a scope; measure ripple and transient response |
| Layout, EMI/EMC, grounding, crosstalk | Scope with a short ground spring; pre-compliance EMI scan; follow the manufacturer layout |
| Thermal: theta_JA depends on copper and airflow; default h is not your enclosure | Thermocouple on the hottest part at maximum load, in the closed enclosure, after 30 min |
| Safety, surge, ESD, fault conditions | Fault-injection tests (short outputs, reverse polarity), ESD gun, current-limited first power-up |

### General
- A passing harness verdict means "consistent with the library's assumed models". Every ASSUMED or UNVERIFIED value above is a place where reality can differ.
- Run the first-article test plan before trusting a design with people, mains voltage, batteries, or structural loads.
