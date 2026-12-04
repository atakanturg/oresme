"""Electronics tools: circuit DSL -> KiCad ERC + connectivity cross-check + ngspice. Same ledger/gate as mechanical."""
from __future__ import annotations

import copy
import json

import numpy as np

from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement, validate
from oresme.tools import parts as catalogue
from oresme.tools import derating, netlist_diff, power
from oresme.tools.circuit import Circuit, CircuitError, connectivity_matches, pin_node, schematic_text, spice_netlist
from oresme.tools.eseries import is_standard, parse_value
from oresme.tools.kicad import KicadError, run_erc
from oresme.tools.pcb import build_pcb, layout_checks, layout_measurements
from oresme.tools.spice import SpiceError, ac_metrics, run_exprs, run_noise, run_op, run_spice, run_spice_vectors, tran_metrics

from .tools import CALC_FUNCS, BaseBox

DOC = """Tools (reply with exactly ONE per turn, as a ```tool JSON block: {"tool": NAME, "args": {...}}):
- set_circuit {circuit, analysis, probes}: store the circuit. `circuit` = {"parts":[{"ref","lib","value"}...],
  "nets":{"NETNAME":["R1.1","C1.2"...]}, "power_flags":[nets driven from outside, e.g. the supply net and GND],
  "no_connect":["U1.5"]}. A part may carry "bench":true (test sources, dummy loads, stand-in sensors/batteries): simulated and in the schematic, but NOT placed on the PCB. Pins are PIN NUMBERS. Net named GND is ground (SPICE node 0). Supported lib ids and pins:
    Device:R (1,2)  Device:C (1,2)  Device:L (1,2)  Device:LED (1=K,2=A)  Device:D (1=K,2=A)
    Simulation_SPICE:VDC (1=+,2=-; value "5" or "DC 5" or "AC 1")  Simulation_SPICE:VSIN (1=+,2=-; value "SIN(0 1 1k)")
    Simulation_SPICE:IDC (1=+,2=-)  Simulation_SPICE:OPAMP (1=+in,2=-in,3=V+,4=V-,5=out)\n    Transistor_BJT:Q_NPN_EBC / Q_PNP_EBC (1=E,2=B,3=C)
  Catalogue parts (real KiCad symbols; ICs are BEHAVIORAL MACRO-MODELS from datasheet-typical numbers (ASSUMED), not vendor models). `value` selects the variant:
    Device:C_Polarized (1=+,2=-; ESR from a harness table)  Device:L_Iron (power inductor; DCR/Isat from a table)  Device:D_Schottky (1N5819|SS34|BAT54)
    Device:D (1N4148|1N4007)  Device:D_Zener (value "5V1")  Device:LED value red|green|yellow|blue|white|ir  Device:R may carry "pkg":0603|0805|1206|2512|axial|axial_0.5W|axial_1W
    (sets power rating + footprint); capacitors may carry "vr" (rated volts, catalogue max 100 V ceramic / 63 V polarized).
    Transistor_FET:2N7002 (1=G,2=S,3=D; also BSS138) | IRLZ44N (1=G,2=D,3=S) NMOS;  BS250 (1=D,2=G,3=S) | IRF9540N (1=G,2=D,3=S; also IRF4905) PMOS;
    Device:Q_NJFET_DGS (1=D,2=G,3=S);  Transistor_BJT value 2N3904|2N3906|2N2222|TIP31C|TIP32C (empty = generic, BF from "bf").
    Simulation_SPICE:OPAMP value LM358|TL072|MCP6002 (real op-amp macro-models: GBW, slew, Vos, Ib, swing, CMRR, noise) or LM393|TLV3201 (comparators); empty = generic.
    Timer:NE555P (1=GND,2=TRIG,3=OUT,4=RST,5=CONT,6=THR,7=DIS,8=VCC)  Regulator_Linear:L7805 (1=IN,2=GND,3=OUT; value L78xx)  LM317_TO-220 (1=ADJ,2=OUT,3=IN)
    AMS1117-3.3 (1=GND,2=OUT,3=IN)  MIC5219-3.3YM5 / LP2985-3.3 (1=IN,2=GND,3=EN,5=OUT)  Regulator_Switching:LM2596S-ADJ buck (1=VIN,2=SW,3=GND,4=FB,5=EN; value "avg" = averaged model)
    MT3608 boost (1=SW,2=GND,3=FB,4=EN,5=IN)  74xGxx:74LVC1G08|00|32|86 (1=A,2=B,3=GND,4=Y,5=VCC) 1G04 (2=A,4=Y)  1G79 D-FF (1=D,2=CLK,3=GND,4=Q,5=VCC)
    Analog_ADC:MCP3201 (SAR input stage; 1=Vref,2=IN+,3=IN-,4=Vss,6=DOUT analog code,8=Vdd)  Analog_DAC:MCP4725xxx-xCH (value "code=N"; 1=OUT,2=VSS,3=VDD)
    Driver_Motor:DRV8871DDA H-bridge (1=GND,2=IN2,3=IN1,5=VM,6=OUT1,8=OUT2)  Device:Transformer_1P_1S (value "10m 1:2 0.98")  Device:Crystal  Device:R_Potentiometer ("wiper":0..1)
    PROTECTION/SENSING/CHARGING/SENSORS (behavioral, library-typical, UNVERIFIED): Device:Fuse (1,2; value "2A"), Device:D_TVS (1,2; bidirectional, value = standoff "12V" or "SMAJ12CA"), Device:Thermistor_NTC (1,2; "10k 3950"),
    Device:Battery (1=+,2=-; value "2Ah", part keys "soc":0..1, "series":1..8; Li-ion OCV table + ESR), Device:Thermocouple (1=+,2=-; value "K 400" = type K, hot junction 400 C, cold junction = circuit temperature `.temp`),
    Battery_Management:MCP73831-2-OT charger (1=STAT,2=VSS,3=VBAT,4=VDD,5=PROG; IREG=1000/RPROG; PROG needs a resistor), Interface_USB:CH224K PD sink (1=VDD,2=CFG2,3=CFG3,4=DP,5=DM,6=CC2,7=CC1,8=VBUS,9=CFG1,10=PG,11=GND),
    Amplifier_Current:INA180A1 (value A1..A4 = gain 20/50/100/200; 1=OUT,2=GND,3=IN+,4=IN-,5=V+), Sensor_Temperature:AD8495 thermocouple amp with cold-junction comp (1=-IN,2=REF,3=-Vs,5=SENSE,6=OUT,7=+Vs,8=+IN; tie SENSE to OUT),
    Power_Protection:USBLC6-2SC6 ESD array (1&6=I/O1,3&4=I/O2,2=GND,5=VBUS; stand-off ~5.25 V), Sensor:BME280 (I2C: 1=GND,2=CSB,3=SDA,4=SCL,5=SDO,6=VDDIO,7=GND,8=VDD; max 3.6 V),
    Sensor_Temperature:MCP9808_MSOP (1=SDA,2=SCL,3=ALERT,4=GND,5=A2,6=A1,7=A0,8=VDD).
    Switch:SW_SPST/SW_Push (value open|closed|close@1m = closes at 1 ms|open@1m = normally-closed contact that opens at 1 ms, e.g. an E-stop)  Relay:Relay_SPDT (value "5V")  Connector_Generic:Conn_01x02..06, Connector:Barrel_Jack, Connector:USB_C_Receptacle_PowerOnly_6P
    (needs 5.1k CC pull-downs), Connector_Generic:Conn_02x20_Odd_Even value PICO (RP2040 board; circuit may carry "assign":{"U1.1":"UART0_TX"} for the pin-function check).
  `analysis` = list of ngspice lines, e.g. [".ac dec 100 1 1meg"] or [".tran 1u 10m", ".meas tran vmax max v(out)"] (or []).
  `probes` = {"ac":["OUT"], "gains_at_hz":[1000], "op_voltages":["OUT"], "op_currents":["V1"]} (all optional).
  Optional `declare` (list of part refs / net names you intend to change): set_circuit then reports structural changes vs the previous circuit
  (dropped/renamed parts, moved pins, merged/split nets, floating nets, unconnected pins) and flags any change outside `declare`. Advice only.
  Every simulate also runs the harness RATINGS CHECK at the simulated operating point (resistor power, capacitor voltage, diode/LED/zener current, transistor
  Ic/Vce/Vds/Pd, regulator input/dissipation/junction temperature/dropout, IC supply ...) -> rate:<class> (>1 = overstressed = gate failure) and rate_worst.
- erc {}: generate the KiCad schematic and run KiCad's ERC; also checks KiCad's netlist equals your simulated netlist.
- simulate {}: run ngspice. Records ac:NODE:{dc_gain_db,f3db_hz,peak_gain_db,gain_db@F}, op:v(NODE), op:isrc(SRC), sim:NAME for .meas.
- worst_case {} / monte_carlo {} / temp_sweep {}: also available in free-form requests: declare probes.tolerances ({"R":0.01,"C":0.1}), probes.mc ({"n":30}), probes.temps ([0,25,50]) in set_circuit, then call the tool; results are mc:/wc:/temp:KEY:min/max and can be claimed (agent-chosen settings, flagged in the report).
- monte_carlo {} / temp_sweep {} / loop_gain {net, downstream, f1?, f2?}: (task fixtures define them; free-form see above) seeded tolerance sampling -> mc:KEY:min/max/mean/std; .temp sweep -> temp:KEY:min/max;
  loop-gain probe: breaks the loop at `net` (pins in `downstream` receive the signal) and records stab:phase_margin_deg / stab:crossover_hz / stab:gain_margin_db.
- layout {tht?}: (after erc passes; run simulate first: power traces are then sized by IPC-2221 from the SIMULATED branch currents, default 1 oz / 10 C rise; for high current you may declare probes.pcb {"oz":2,"rise_c":20} in set_circuit) generate a KiCad PCB from the circuit (library footprints, auto-placed, auto-routed, 2 layers),
  run KiCad DRC with default rules; records drc_violations and unconnected_items. tht=true uses through-hole R/C/L/LED/D (default 0805 SMD).
  A clean DRC is not a manufacturability claim. Requirements may bind drc_violations / unconnected_items.
- calc {function, args}: unit-safe calculation (informational). Functions: """ + ", ".join(sorted(CALC_FUNCS)) + """
- worst_case {}: (only if the task defines tolerances) re-simulates AC probes over component-tolerance corners and records
  wc:ac:NODE:METRIC:min / :max. Requirements may bind these.
- xcheck {name, expr, metric, tol_pct?}: (free-form) HAND-CALCULATION cross-check: `expr` is arithmetic over your part values (R1, C1, L1 ... = their values) with sqrt/log10/exp/atan/db/pi; it is compared with a
  simulated metric you name (e.g. a buck's ripple, an RC corner, a gain). Required (E-XCHK-1/2) when the request matches an object class; it is printed in REPORT.md as the proof artifact.
- claim {text, metric, comparator, target, tolerance}: (free-form requests only) state one behaviour the user asked for as a
  checkable requirement on a metric `simulate` has recorded, e.g. {"text":"gain 8-12 at 1 kHz","metric":"ac:OUT:gain_db@1000","comparator":">=","target":18}.
  Make one claim per bound (>= and <=). You must claim every numeric behaviour in the request; finish needs at least one passing claim.
  The report shows your bench and claims to the user, who can audit them.
- ask_user {question, default, why}: ask the human one design-changing question with a default (returned if nobody can answer; record it as an assumption).
- concept {criteria, alternatives, chosen, innovation, override_reason?}: (playbook specs) record the CONCEPT MATRIX before any design-writing tool: criteria [{"name","weight"}]; alternatives
  [{"name","summary","scores":{criterion:0-10},"calc":{"expr","inputs":{...}},"rejected_reason"}] (>=3, each hand-calc backed); chosen; innovation {"contradiction","principle","prior_art":[lab/references name|"ext:src"],"simpler"}.
- backer {id, expr, inputs, metric, tol_pct?}: (playbook specs) independent first-principles hand calculation for a required backer id vs a current model/sim metric; disagreement downgrades that metric to assumed.
- weakest {}: (playbook specs) ranked weakest-link report (lowest margin, least evidenced, most complex joint); finish needs an iteration aimed at it unless diminishing returns.
- status {}: requirements vs current measurements.   - finish {}: ask the harness to verify; the harness decides."""


class ElecBox(BaseBox):
    def t_set_circuit(self, circuit: dict, analysis: list | None = None, probes: dict | None = None, declare: list | None = None) -> str:
        old = self.st.script
        try:
            self.st.script = json.dumps({"circuit": circuit, "analysis": analysis or [], "probes": probes or {}}, sort_keys=True)
            self._load()
        except (CircuitError, KeyError, ValueError, TypeError) as e:
            self.st.script = old        # a rejected circuit never replaces the current design
            return f"circuit rejected: {e}"
        self.st.params = {}
        try:        # per-edit structural check vs the previous version: tool output / advice only, never the ledger
            prev = json.loads(old)["circuit"] if old else None
            cur = Circuit.from_json(copy.deepcopy(circuit))
            nd = "\n" + netlist_diff.check(prev, circuit, declare if isinstance(declare, list) else None,
                                           {p["ref"]: list(p["_pins"]) for p in cur.parts})
        except Exception as ex:      # advice must never break set_circuit
            nd = f"\nnetlist check unavailable: {type(ex).__name__}: {ex}"
        extra = " (the task's fixed test fixture, analysis and probes are applied automatically)" if self.st.spec.sim else ""
        return f"circuit stored (hash {self.st.design_hash()}){extra}; previous measurements are stale. Call erc and simulate.{nd}"

    def _load(self, variant: str | None = None, dut: dict | None = None):
        if not self.st.script:
            raise CircuitError("no circuit yet; call set_circuit")
        d = json.loads(self.st.script)
        sim = self.st.spec.sim
        if not sim:
            return Circuit.from_json(d["circuit"]), d["analysis"], d["probes"]
        # harness-owned fixture: stimulus, supplies, analysis and probes are fixed by the task
        ckt = json.loads(json.dumps(dut if dut is not None else d["circuit"]))
        var = (sim.get("variants") or {}).get(variant) if variant else None
        fx = var["fixture"] if var else sim["fixture"]
        used = {p["ref"] for p in ckt["parts"]}
        clash = [p["ref"] for p in fx["parts"] if p["ref"] in used]
        if clash:
            raise CircuitError(f"references {clash} are reserved by the test fixture; rename your parts")
        if any(p["lib"].startswith("Simulation_SPICE:V") or p["lib"].startswith("Simulation_SPICE:I") for p in ckt["parts"]):
            raise CircuitError("the test fixture supplies all sources and supplies; your circuit must not contain any")
        ckt["parts"] += fx["parts"]
        for net, pins in fx["nets"].items():
            ckt["nets"][net] = list(ckt["nets"].get(net, [])) + pins
        ckt["power_flags"] = sorted(set(ckt.get("power_flags", [])) | set(fx.get("power_flags", [])))
        ckt["no_connect"] = sorted(set(ckt.get("no_connect", [])) | set(fx.get("no_connect", [])))
        return Circuit.from_json(ckt), (var or {}).get("analysis", sim["analysis"]), (var or {}).get("probes", sim["probes"])

    def t_claim(self, text: str, metric: str, comparator: str, target: float, tolerance: float = 0.0) -> str:
        if self.st.spec.sim:
            return "this task has a fixed test fixture and fixed requirements; claims are for free-form requests"
        have = sorted(m.metric for m in self.st.current_measurements() if m.evidence == Evidence.SIMULATED)
        if metric not in have:
            return f"error: metric {metric!r} is not a current simulated measurement; run simulate first. Available: {have}"
        try:        # circ1: refuse claims that cannot fail (constant .meas, echo of a stimulus source, readback of an ideal test source)
            from oresme.tools.claim_audit import audit
            d = json.loads(self.st.script)
            bad = audit(d["circuit"], d.get("analysis", []), [(metric, comparator, float(target))])["tautologies"]
            if bad:
                return "claim rejected: " + bad[0][1] + ". Claim a quantity the DESIGN produces (an output node, a gain, a threshold crossing measured with v()/i() of the circuit)."
        except (KeyError, ValueError, TypeError):
            pass
        n = 1 + sum(r.id.startswith("CLAIM-") for r in self.st.spec.requirements)
        try:
            req = Requirement(f"CLAIM-{n}", f"{text} (agent-authored bench)", metric, comparator, float(target), "", float(tolerance))
        except ValueError as e:
            return f"error: {e}"
        self.st.spec.requirements.append(req)
        return f"claim {req.id} registered: {metric} {comparator} {target}. It is gated at finish."

    def t_xcheck(self, name: str, expr: str, metric: str, tol_pct: float = 15.0) -> str:
        """Hand-calculation cross-check: evaluate `expr` (numbers, part refs such as R1/C1/L1 = their values, + - * / **, sqrt log10 log exp sin cos atan abs min max db pi)
        and compare with the current simulated `metric`. Records xcheck:NAME:err_pct; printed in REPORT.md as the proof artifact."""
        from .freeform import eval_expr, part_values
        if self.st.spec.sim:
            return "this task has a fixed fixture; cross-checks are for free-form requests"
        have = {m.metric: m for m in self.st.current_measurements() if m.evidence == Evidence.SIMULATED}
        if metric not in have:
            return f"error: metric {metric!r} is not a current simulated measurement; run simulate first. Available: {sorted(have)}"
        try:
            d = json.loads(self.st.script)
            calc = eval_expr(expr, part_values(d["circuit"]))
        except (ValueError, ZeroDivisionError, SyntaxError, OverflowError, KeyError, TypeError) as e:
            return f"error: {e}"
        import ast as _ast
        used = {n.id for n in _ast.walk(_ast.parse(expr, mode="eval")) if isinstance(n, _ast.Name)}
        dut = {p_["ref"] for p_ in d["circuit"]["parts"] if not p_.get("bench")}
        if not used & dut:
            return ("xcheck rejected: the hand calculation must use at least one part of YOUR design (a non-bench ref such as R1, C1, L1); a calculation from only numbers or bench "
                    f"parts ({sorted(used)}) restates the claim rather than checking the circuit")
        sim = have[metric].value
        tol = min(max(float(tol_pct), 0.1), 25.0)
        err = abs(sim - calc) / max(abs(calc), 1e-12) * 100.0
        xs = [x for x in getattr(self.st, "xchecks", []) if not (x["name"] == name and x["hash"] == self.st.design_hash())]
        xs.append(dict(name=name, expr=expr, calc=calc, metric=metric, sim=sim, err_pct=err, tol=tol, ok=bool(err <= tol), hash=self.st.design_hash()))
        self.st.xchecks = xs
        return f"xcheck {name}: hand calc {expr} = {calc:.6g}; simulated {metric} = {sim:.6g}; difference {err:.2f} % ({'OK' if err <= tol else 'EXCEEDS'} {tol:g} % tolerance)"

    def _freeform(self) -> bool:
        return not self.st.spec.sim and all(r.id.startswith("CLAIM-") for r in self.st.spec.requirements)

    def _report(self):
        reqs, ms = self._all_requirements(), self.st.current_measurements()
        if self._freeform():       # free-form: ERC alone says nothing about behaviour: >=1 simulated claim, claim integrity, class checklist, hand cross-check (agent/freeform.py)
            from .freeform import extras
            r2, m2 = extras(self.st)
            reqs, ms = reqs + r2, ms + m2
        return validate(*self._pb(reqs, ms))

    def t_erc(self) -> str:
        c, _a, _p = self._load()
        self.st.build_n += 1
        wd = self.st.project / f"elec{self.st.build_n}"
        wd.mkdir(parents=True, exist_ok=True)
        sch = wd / "design.kicad_sch"
        sch.write_text(schematic_text(c, "oresme"))
        ms = run_erc(sch)
        ok, msg = connectivity_matches(c, sch)
        ms.append(Measurement("connectivity_ok", 1.0 if ok else 0.0, Evidence.CALCULATED, "kicad netlist vs DSL"))
        dut = [p_ for p_ in json.loads(self.st.script)["circuit"]["parts"] if not p_.get("bench")]
        series = (self.st.spec.sim or {}).get("e_series")
        if series:
            bad = [p["ref"] for p in dut if p["lib"] in ("Device:R", "Device:C", "Device:L")
                   and not is_standard(parse_value(p.get("value", "0")), series)]
            ms.append(Measurement("nonstandard_values", float(len(bad)), Evidence.CALCULATED, f"values not in {series}: {bad}"))
        ms.append(Measurement("part_count", float(len(dut)), Evidence.CALCULATED, "count of parts in the circuit under test"))
        dcirc = json.loads(self.st.script)["circuit"]
        sysc = catalogue.system_checks(c.parts, c.nets, (self.st.spec.sim or {}).get("output_rails"))
        if any(catalogue.part_kind(p) for p in c.parts):
            for k, (val, det) in sysc.items():
                ms.append(Measurement(k, val, Evidence.CALCULATED, det))
        if any(catalogue.part_kind(p) for p in c.parts):      # datasheet pin/constraint table (tools/pincheck.py; library-typical, unverified values)
            from oresme.tools import pincheck
            for k, (val, det) in pincheck.pin_metrics(c.parts, c.nets, (self.st.spec.sim or {}).get("fixture"), c.power_flags, c.no_connect, only={p["ref"] for p in dut}).items():
                ms.append(Measurement(k, val, Evidence.CALCULATED, det))
        for k, (val, det) in catalogue.firmware_check(c.parts, c.pin_net, c.nets, dcirc.get("assign", {})).items():
            ms.append(Measurement(k, val, Evidence.CALCULATED, det))
        for m in ms:
            self.st.record(m)
        self.st.step, self.st.built_hash = sch, self.st.design_hash()
        return "ERC: " + ", ".join(f"{m.metric}={m.value:g}" for m in ms) + ("" if ok else f"\nCONNECTIVITY MISMATCH: {msg}")

    def t_layout(self, tht: bool = False) -> str:
        c, _a, _p = self._load()
        h = self.st.design_hash()
        if self.st.ledger.get("erc_errors", (None, None))[1] != h or self.st.ledger["erc_errors"][0].value != 0 or \
                self.st.ledger.get("connectivity_ok", (None, None))[1] != h:
            return "layout refused: run erc on this circuit first and fix its errors"
        wd = self.st.project / f"elec{self.st.build_n}"
        wd.mkdir(parents=True, exist_ok=True)
        pcb = wd / "design.kicad_pcb"
        nc = (self.st.spec.sim or {}).get("net_currents")
        derived = ""
        if nc is None:       # circ1: free-form request: size the power traces from the SIMULATED branch currents (IPC-2221), not from nothing
            bi = getattr(self, "_branch_i", None)
            if bi and bi[0] == h:
                nc = {}
                pmap = {p_["ref"]: p_ for p_ in c.parts}
                for pr, net in c.pin_net.items():
                    ref, _, num = pr.partition(".")
                    if net in ("GND", "0") or ref not in bi[1]:
                        continue
                    info_p = catalogue.PARTS.get(pmap[ref]["lib"]) or {}
                    if info_p.get("kind") in ("nmos", "pmos", "jfet") and num not in (info_p["roles"].get("d"), info_p["roles"].get("s")):
                        continue      # the gate carries no load current
                    if pmap[ref].get("bench"):
                        continue
                    nc[net] = max(nc.get(net, 0.0), bi[1][ref])
                nc = {n: round(i, 3) for n, i in nc.items() if i >= 0.25}
                derived = f"; trace widths sized by IPC-2221 from simulated branch currents {nc}" if nc else ""
            else:
                derived = "; NOTE: run simulate on this circuit BEFORE layout so power traces are sized from simulated currents (IPC-2221)"
        rise_c, oz = 10.0, 1.0
        try:        # the agent may choose copper weight and allowed temperature rise (manufacturing choices); bounded, and shown in the measurement source
            pr = json.loads(self.st.script).get("probes", {}).get("pcb", {}) if self.st.script else {}
            rise_c, oz = min(max(float(pr.get("rise_c", 10.0)), 5.0), 30.0), (2.0 if float(pr.get("oz", 1.0)) >= 2.0 else 1.0)
        except (ValueError, TypeError, AttributeError):
            pass
        if (rise_c, oz) != (10.0, 1.0):
            derived += f"; copper {oz:g} oz, allowed rise {rise_c:g} C (agent-chosen via probes.pcb)"
        best = None
        for mg in (0.0, 2.5, 4.0, 6.0):        # a DRC violation (courtyard overlap, spacing) is retried with more room between parts; the cleanest board is kept
            info = build_pcb(c, pcb, bool(tht), net_currents=nc, rise_c=rise_c, oz=oz, min_gap=mg, silk_refs=True)
            try:
                ms = layout_measurements(pcb) + layout_checks(c, info, __import__('oresme.tools.pcb', fromlist=['x']).power_classes(c, nc, info.get('pour')), rise_c, oz)
            except KicadError as e:
                return f"layout failed: KiCad DRC could not read the board: {e}"
            bad_n = sum(m.value for m in ms if m.metric in ("drc_violations", "unconnected_items"))
            if best is None or bad_n < best[0]:
                best = (bad_n, info, ms, pcb.read_text())
            if bad_n == 0:
                break
        _, info, ms, text = best
        pcb.write_text(text)
        try:        # engineering-quality audit of the written board (width vs current, footprint vs value, silk refs, hot loop)
            from oresme.tools.pcbaudit import audit
            ams, self.st.pcb_fixes = audit(pcb, nc, rise_c, oz, default_a=1.0)
            ms = ms + ams
        except Exception as e:
            self.st.pcb_fixes = [f"pcb audit failed to run: {e}"]
        for m in ms:
            self.st.record(m)
        self.st.pcb, self.st.pcb_hash = pcb, h
        bad = f"; NOT ROUTED: {info['failed_nets']}" if info["failed_nets"] else ""
        return ("layout: " + ", ".join(f"{m.metric}={m.value:g}" for m in ms) + f"; board {info['size_mm'][0]:g}x{info['size_mm'][1]:g} mm{derived}; footprints "
                + ", ".join(f"{r}={f.split(':')[1]}" for r, f in info["footprints"].items()) + bad + " (KiCad DRC, default rules)")

    # ------------------------------------------------------------------ simulation
    @staticmethod
    def _cdict(c: Circuit) -> dict:
        return {"parts": [{k: v for k, v in p.items() if not k.startswith("_")} for p in c.parts], "nets": {n: list(p) for n, p in c.nets.items()},
                "power_flags": list(c.power_flags), "no_connect": list(c.no_connect)}

    def _collect(self, c: Circuit, analysis: list, probes: dict, wd, bf_scale: dict | None = None, include_meas: bool = True) -> dict[str, float]:
        """Every simulated figure the task's probes ask for, for ONE circuit instance (nominal or a tolerance corner)."""
        net = spice_netlist(c, analysis, bf_scale=bf_scale)
        lowered = [a.strip().lower() for a in analysis]
        has_ac = any(a.startswith(".ac") for a in lowered)
        has_tran = any(a.startswith(".tran") for a in lowered)
        body = "\n".join(l for l in net.splitlines() if not l.strip().lower().startswith(".meas")) + "\n"
        out: dict[str, float] = {}
        if has_ac:
            for node in probes.get("ac", []):
                ac_in = probes.get("ac_in")
                f, v = run_spice_vectors(body, [node] + ([ac_in] if ac_in else []), wd / f"ac_{node}")
                h = v[node] / v[ac_in] if ac_in else v[node]
                for k, val in ac_metrics(f, h, probes.get("gains_at_hz"), probes.get("ac_windows")).items():
                    out[f"ac:{node}:{k}"] = val
        if has_tran and probes.get("tran"):
            tp = probes["tran"]
            for node in tp["nodes"]:
                t, v = run_spice_vectors(body, [node], wd / f"tran_{node}")
                for k, val in tran_metrics(t, v[node], tp["window"]).items():
                    out[f"tran:{node}:{k}"] = val
        if has_tran and probes.get("pwr"):
            out.update(self._pwr(c, body, probes["pwr"], wd / "pwr"))
        if has_tran and probes.get("thd"):
            th = probes["thd"]
            t, v = run_spice_vectors(body, [th["node"]], wd / "thd")
            out.update(power.thd_percent(t, v[th["node"]], th["f0"], th.get("window"), th.get("nharm", 9)))
        if has_tran and probes.get("adc"):
            ad = probes["adc"]
            t, v = run_spice_vectors(body, [ad["out"], ad["src"]], wd / "adc")
            lsb = ad["vref"] / 2 ** ad["bits"]
            tk = np.arange(int(np.ceil(ad["window"][0] * ad["fs"])), int(ad["window"][1] * ad["fs"])) / ad["fs"] + 0.9 * ad["tacq"]
            err = (np.interp(tk, t, v[ad["out"]]) - np.interp(tk, t, v[ad["src"]])) / lsb
            out.update({"adc:max_err_lsb": float(np.abs(err).max()), "adc:rms_err_lsb": float(np.sqrt((err ** 2).mean()))})
        if probes.get("sweep"):
            sw = probes["sweep"]
            ref = sw["src"]
            pre = "I_" if any(p["ref"] == ref and p["lib"].endswith("IDC") for p in c.parts) else "V_"
            dcb = "\n".join(l for l in net.splitlines() if not l.strip().lower().startswith((".ac", ".tran", ".dc", ".meas", ".op"))) \
                + f"\n.dc {pre}{ref} {sw['start']} {sw['stop']} {sw['step']}\n"
            x, v = run_spice_vectors(dcb, [sw["out"]], wd / "sweep")
            y = v[sw["out"]]
            nom = sw.get("nominal", float(y[0]))
            out.update({"sweep:vout_min_v": float(y.min()), "sweep:vout_max_v": float(y.max()),
                        "sweep:vout_dev_pct": 100.0 * float(np.abs(y - nom).max()) / abs(nom)})
        if probes.get("stab"):
            out.update(self._stab(c, probes["stab"], wd / "stab"))
        if probes.get("noise"):
            nz = probes["noise"]
            nb = "\n".join(l for l in net.splitlines() if not l.strip().lower().startswith((".ac", ".tran", ".dc", ".meas", ".op")))
            r = run_noise(nb, nz["out"], nz["src"], nz.get("f1", 10), nz.get("f2", 1e5), wd / "noise")
            out.update({"noise:onoise_uv": 1e6 * r["onoise_v"], "noise:inoise_uv": 1e6 * r["inoise_v"]})
        if probes.get("op_voltages") or probes.get("op_currents"):
            op_net = "\n".join(l for l in net.splitlines() if not l.strip().startswith((".ac", ".tran", ".dc", ".meas"))) + "\n"
            for k, val in run_op(op_net, probes.get("op_voltages", []), probes.get("op_currents", []), wd / "op").items():
                out[f"op:{k}"] = val
        if include_meas and not has_ac and any(a.startswith(".meas") for a in lowered):
            for m in run_spice(net, wd / "meas"):
                out[f"sim:{m.metric}"] = m.value
        return out

    def _pwr(self, c: Circuit, body: str, tp: dict, wd) -> dict[str, float]:
        """Supply metrics from one transient: efficiency (time-averaged Pout/Pin), ripple, load-step response, start-up."""
        src = tp["vin_src"]
        vin_node = pin_node(c, src, 1)
        vecs = [tp["out"], vin_node, f"i(v_{src.lower()})"] + ([f"i(v_{tp['load_src'].lower()})"] if tp.get("load_src") else [])
        t, v = run_spice_vectors(body, vecs, wd)
        vout = v[tp["out"]]
        iout = v[vecs[3]] if tp.get("load_src") else vout / parse_value(next(p for p in c.parts if p["ref"] == tp["load_r"])["value"])
        res = power.supply_metrics(t, vout, v[vin_node], -v[vecs[2]], iout, tp["window"])
        if tp.get("step"):
            s = tp["step"]
            res.update(power.step_metrics(t, vout, s["t"], s["end"], s.get("band_pct", 2.0)))
        if tp.get("startup"):
            res.update(power.startup_metrics(t, vout, tp["startup"]))
        return res

    def _stab(self, c: Circuit, sp: dict, wd) -> dict[str, float]:
        import re
        d = self._cdict(c)
        for p in d["parts"]:        # only the loop-break source may excite the circuit
            if p["lib"].startswith("Simulation_SPICE:V"):
                p["value"] = re.sub(r"\bAC\s+[-+0-9.eE]+(\s+[-+0-9.eE]+)?", "", p["value"]).strip() or "0"
        d2, lb = power.insert_loop_break(d, sp["net"], sp["downstream"])
        c2 = Circuit.from_json(d2)
        net = spice_netlist(c2, [f".ac dec {sp.get('pts', 60)} {sp.get('f1', 1)} {sp.get('f2', 1e8)}"])
        f, v = run_spice_vectors(net, [sp["net"], lb], wd)
        return power.loop_margins(f, -v[sp["net"]] / v[lb])

    def _rate(self, c: Circuit, analysis: list, probes: dict, wd) -> dict[str, tuple[float, str]]:
        """Harness ratings check at the simulated operating point. DC op when there is no transient (AC excursions are NOT included)."""
        dut_refs = {p["ref"] for p in json.loads(self.st.script)["circuit"]["parts"] if not p.get("bench")}     # bench-only parts are not candidate BOM parts
        ta = float((self.st.spec.sim or {}).get("ambient_c", 25.0))
        keep = [a for a in analysis if a.strip().lower().startswith((".tran", ".temp", ".options", ".param", ".ic"))]
        net = spice_netlist(c, keep, sense=True)
        need: list[str] = []

        def rec(e):
            if e not in need:
                need.append(e)
            return np.zeros(16)
        catalogue.rating_stresses(c, rec, ta)
        for p_ in c.parts:
            if p_["lib"] == "Simulation_SPICE:VDC":
                rec(f"i(v_{p_['ref'].lower()})")
        need = [e for e in need if e != "time"]
        if not need:
            return {}
        x, vals = run_exprs(net, need, wd)
        w = probes.get("pwr", {}).get("window")
        window = None
        if w and x.size > 8:
            idx = np.where((x >= w[0]) & (x <= w[1]))[0]
            window = (int(idx[0]), int(idx[-1]) + 1) if idx.size > 3 else None
        get = lambda e: x if e == "time" else vals[e]
        # Fixed test fixture components define the load/stimulus and are not candidate BOM parts.
        # Keep using the complete assembled circuit for electrical stress calculations, then only
        # gate/report stresses for DUT refs. Fixture refs are reserved by _load() against spoofing.
        br: dict[str, float] = {}
        allst = catalogue.rating_stresses(c, get, ta, window, br)
        for p_ in c.parts:     # independent DC sources: the current they deliver is the supply entry current (needed for PCB trace sizing)
            if p_["lib"] == "Simulation_SPICE:VDC" and f"i(v_{p_['ref'].lower()})" in vals:
                br[p_["ref"]] = float(np.abs(vals[f"i(v_{p_['ref'].lower()})"]).max())
        self._branch_i = (self.st.design_hash(), br)
        self._stresses = [s for s in allst if s.ref in dut_refs]
        return catalogue.rate_summary(self._stresses)

    def _record_rating(self, c: Circuit, analysis: list, probes: dict, wd) -> list[str]:
        dut_refs = {p["ref"] for p in json.loads(self.st.script)["circuit"]["parts"] if not p.get("bench")}
        dut_parts = [p for p in c.parts if p["ref"] in dut_refs]
        if not any(catalogue.part_kind(p) for p in dut_parts):
            return []
        try:
            summ = self._rate(c, analysis, probes, wd / "rate")
            src = "ngspice operating point/transient + catalogue datasheet-typical limits (assumed); ratio > 1 = overstress"
        except (SpiceError, KeyError, ValueError, IndexError) as e:
            classes = {f"rate:{catalogue.KIND_CLASS.get(catalogue.part_kind(p), catalogue.part_kind(p))}" for p in dut_parts if catalogue.part_kind(p)}
            summ = {k: (99.0, f"ratings check could not run: {str(e)[-200:]}") for k in classes}
            summ["rate_worst"] = (99.0, "ratings check could not run")
            src = "ratings check failed"
        lines = []
        for k, (ratio, detail) in summ.items():
            self.st.record(Measurement(k, ratio, Evidence.SIMULATED, f"{src}: {detail}"))
            lines.append(f"{k} = {ratio:.3g}  [{detail}]")
        if summ and getattr(self, "_stresses", None):       # derating policy (advisory metric; the E-RATE-<class> gates above are unchanged)
            try:
                pol, _ = derating.get_policy((self.st.spec.sim or {}).get("derating_policy"))
            except ValueError:
                pol = derating.DEFAULT_POLICY
            ratio, detail = derating.policy_summary(self._stresses, pol)
            self.st.record(Measurement("rate_policy", ratio, Evidence.SIMULATED, f"{src}; {detail}"))
            lines.append(f"rate_policy = {ratio:.3g}  [{detail}]")
        return lines

    def _all_collect(self, tweak=None, extra_analysis: list | None = None, wd=None, include_meas: bool = True) -> dict[str, float]:
        """Nominal figures (+ every fixture variant, prefixed NAME:, + derived differences). `tweak(circuit) -> bf_scale` perturbs each assembled circuit."""
        sim = self.st.spec.sim or {}
        names = [None] + list(sim.get("variants") or {})
        vals: dict[str, float] = {}
        for nm in names:
            c, analysis, probes = self._load(nm)
            bf = tweak(c) if tweak else None
            analysis = list(analysis) + (extra_analysis or [])
            got = self._collect(c, analysis, probes, wd / (nm or "base"), bf, include_meas=include_meas)
            vals.update({(f"{nm}:{k}" if nm else k): v for k, v in got.items()})
        for dv in sim.get("derived") or []:
            if dv["a"] in vals and dv["b"] in vals:
                vals[f"der:{dv['name']}"] = vals[dv["a"]] - vals[dv["b"]]
        return vals

    def t_simulate(self) -> str:
        wd = self.st.project / f"sim{self.st.build_n + 1}"
        c, analysis, probes = self._load()
        vals = self._all_collect(wd=wd)
        if not vals:
            return "nothing to simulate: the analysis/probes produce no figures"
        macro = any(catalogue.part_kind(p) in catalogue.IC_KINDS for p in c.parts)
        src = "ngspice (generic device models" + ("; IC models are behavioral macro-models from datasheet-typical numbers (assumed))" if macro else ")")
        lines = []
        for k, val in vals.items():
            self.st.record(Measurement(k, val, Evidence.SIMULATED, src))
            lines.append(f"{k} = {val:.5g}")
        rl = self._record_rating(c, analysis, probes, wd)
        return ("simulation results:\n" + "\n".join(lines) + ("\nratings check (>1 = part overstressed):\n" + "\n".join(rl) if rl else "")
                + "\nmodels are generic (LED ~1.9 V, diode 1N4148-like, BJT BF=200, op-amp GBW 1 MHz); catalogue ICs are datasheet-typical macro-models; real parts differ.")

    @staticmethod
    def _tol_vars(c: Circuit, tol: dict):
        kinds = {"Device:R": "R", "Device:C": "C", "Device:C_Polarized": "C", "Device:L": "L", "Device:L_Iron": "L"}
        var = [(p["ref"], kinds[p["lib"]]) for p in c.parts if p["lib"] in kinds and kinds[p["lib"]] in tol]
        var += [(p["ref"], "BF") for p in c.parts if p["lib"].startswith("Transistor_BJT") and "BF" in tol]
        return var

    @staticmethod
    def _apply(cc: Circuit, factors: dict[str, tuple[str, float]]) -> dict:
        """Scale values of parts named in `factors` {ref: (kind, factor)}; returns the BJT BF scale map. Refs absent from `cc` are skipped."""
        bf = {}
        for p in cc.parts:
            if p["ref"] in factors:
                kind, f = factors[p["ref"]]
                if kind == "BF":
                    bf[p["ref"]] = f
                else:
                    p["value"] = repr(parse_value(p.get("value", "0")) * f)
        return bf

    def _record_spread(self, prefix: str, acc: dict[str, list[float]], stats: tuple[str, ...], why: str) -> list[str]:
        import math
        lines = []
        for key, vals in acc.items():
            arr = np.array(vals, float)
            ok = not np.isnan(arr).any()            # a sample where the quantity does not exist must not pass
            fn = {"min": np.min, "max": np.max, "mean": np.mean, "std": np.std}
            for st in stats:
                val = float(fn[st](arr)) if ok else float("nan")
                self.st.record(Measurement(f"{prefix}:{key}:{st}", val, Evidence.SIMULATED, why))
                lines.append(f"{prefix}:{key}:{st} = {val:.5g}")
        return lines

    def _simcfg(self) -> dict:
        """Harness-owned spec.sim when the task has a fixture; for free-form requests the analysis settings the agent declared in its own `probes`
        (tolerances / temps / mc / wc_n), clamped to bounded sizes. Results are labelled agent-chosen in the measurement source."""
        if self.st.spec.sim:
            return self.st.spec.sim
        try:
            pr = json.loads(self.st.script).get("probes", {}) if self.st.script else {}
        except (ValueError, TypeError):
            return {}
        cfg = {}
        if isinstance(pr.get("tolerances"), dict):
            cfg["tolerances"] = {k: min(float(v), 0.5) for k, v in pr["tolerances"].items() if k in ("R", "C", "L", "BF")}
        if isinstance(pr.get("temps"), list):
            cfg["temps"] = [float(t) for t in pr["temps"]][:9]
        if isinstance(pr.get("mc"), dict):
            cfg["mc"] = {"n": min(int(pr["mc"].get("n", 30)), 60), "seed": int(pr["mc"].get("seed", 1)), "dist": pr["mc"].get("dist", "gauss")}
        if pr.get("wc_n"):
            cfg["wc_n"] = min(int(pr["wc_n"]), 64)
        return cfg

    def t_worst_case(self) -> str:
        import itertools, random
        sim = self._simcfg()
        tol = sim.get("tolerances")
        if not tol:
            return "no tolerances defined (set probes.tolerances, e.g. {\"R\":0.01,\"C\":0.1}, in set_circuit); nothing to do"
        c, analysis, probes = self._load()
        var = self._tol_vars(c, tol)
        if len(var) <= 8:
            corners = list(itertools.product((-1, 1), repeat=len(var)))
        else:
            rng = random.Random(0)      # seeded: the gate must be reproducible
            corners = [tuple(rng.choice((-1, 1)) for _ in var) for _ in range(int(sim.get("wc_n", 256)))]
        acc: dict[str, list[float]] = {}
        for k, corner in enumerate(corners):
            fac = {ref: (kind, 1 + sgn * tol[kind]) for (ref, kind), sgn in zip(var, corner)}
            vals = self._all_collect(lambda cc, fac=fac: self._apply(cc, fac), wd=self.st.project / f"wc{self.st.build_n}" / f"{k}", include_meas=False)
            for key, val in vals.items():
                acc.setdefault(key, []).append(val)
        lines = self._record_spread("wc", acc, ("min", "max"), f"{len(corners)} tolerance corners {tol}")
        return f"worst case over {len(corners)} corners (tolerances {tol}):\n" + "\n".join(lines)

    def t_monte_carlo(self) -> str:
        import random
        sim = self._simcfg()
        mc = sim.get("mc")
        if not mc:
            return "no Monte-Carlo run defined (set probes.mc, e.g. {\"n\":30} plus probes.tolerances, in set_circuit); nothing to do"
        tol = mc.get("tolerances") or sim.get("tolerances") or {}
        c, _a, _p = self._load()
        var = self._tol_vars(c, tol)
        rng = random.Random(int(mc.get("seed", 1)))       # seeded: the gate must be reproducible
        n = int(mc.get("n", 30))
        acc: dict[str, list[float]] = {}
        for k in range(n):
            if mc.get("dist", "gauss") == "uniform":
                fac = {ref: (kind, 1 + rng.uniform(-tol[kind], tol[kind])) for ref, kind in var}
            else:      # 3-sigma = tolerance, truncated at the tolerance
                fac = {ref: (kind, 1 + max(-tol[kind], min(tol[kind], rng.gauss(0, tol[kind] / 3)))) for ref, kind in var}
            vals = self._all_collect(lambda cc, fac=fac: self._apply(cc, fac), wd=self.st.project / f"mc{self.st.build_n}" / f"{k}", include_meas=False)
            for key, val in vals.items():
                acc.setdefault(key, []).append(val)
        lines = self._record_spread("mc", acc, ("min", "max", "mean", "std"), f"{n} seeded Monte-Carlo samples (seed {mc.get('seed', 1)}, {mc.get('dist', 'gauss')}) {tol}")
        return f"Monte-Carlo n={n}:\n" + "\n".join(lines)

    def t_temp_sweep(self) -> str:
        sim = self._simcfg()
        temps = sim.get("temps")
        if not temps:
            return "no temperature sweep defined (set probes.temps, e.g. [0,25,50], in set_circuit); nothing to do"
        acc: dict[str, list[float]] = {}
        for T in temps:
            vals = self._all_collect(extra_analysis=[f".temp {T}"], wd=self.st.project / f"temp{self.st.build_n}" / f"{T}", include_meas=False)
            for key, val in vals.items():
                acc.setdefault(key, []).append(val)
        lines = self._record_spread("temp", acc, ("min", "max"), f"ngspice .temp sweep {temps} C (behavioral models drift only via their documented tempcos)")
        return f"temperature sweep {temps} C:\n" + "\n".join(lines)

    def t_loop_gain(self, net: str, downstream: list, f1: float = 1.0, f2: float = 1e8) -> str:
        c, _a, _p = self._load()
        try:
            r = self._stab(c, {"net": net, "downstream": list(downstream), "f1": f1, "f2": f2}, self.st.project / f"stab{self.st.build_n}")
        except (ValueError, SpiceError, KeyError, CircuitError) as e:
            return f"loop_gain failed: {e}"
        for k, val in r.items():
            self.st.record(Measurement(k, val, Evidence.SIMULATED, f"ngspice .ac loop gain, loop broken at net {net} (agent-chosen break point)"))
        return "loop gain: " + ", ".join(f"{k}={val:.4g}" for k, val in r.items())
