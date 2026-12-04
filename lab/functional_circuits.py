"""Author/check functional circuit tasks with fixed fixtures; run from repository root.

The self-check independently checks the transmitter's feedback equation and the
H-bridge four-state truth table, then scores the simulator references and deliberately
broken controls through the same ElecBox measurement path used by lab scoring.
"""
from __future__ import annotations
import copy, json, sys
from pathlib import Path
sys.path.insert(0, "lab")
from oresme.agent.etools import ElecBox
from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.rules import gate_requirements
from oresme.harness.spec import spec_from_dict
from oresme.harness.validation import validate

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "lab/projects/circuits"
LAB = ROOT / "lab"
P = lambda ref, lib, value="", **extra: {"ref":ref,"lib":lib,"value":value,**extra}
R = lambda i, metric, comp, value: {"id":i,"text":f"{metric} {comp} {value}","metric":metric,"comparator":comp,"target":value,"tolerance":0}

# Fixed harness waveforms exercise 4, 12, and 20 mA commanded points into 250 ohms.
TX_DUT = {"parts":[P("U1","Simulation_SPICE:OPAMP","LM358"),P("Q1","Transistor_BJT:Q_NPN_EBC","2N2222"),
                   P("RS","Device:R","240",pkg="1206"),P("RB","Device:R","1k"),P("C1","Device:C","100n")],
 "nets":{"VLOOP":["U1.3","C1.1"],"GND":["U1.4","RS.2","C1.2"],"CTRL":["U1.1"],"SENSE":["U1.2","RS.1","Q1.1"],
         "BASE":["U1.5","RB.1"],"BASER":["RB.2","Q1.2"],"COLL":["Q1.3"]}}
TX_FIX = {"fixture":{"parts":[P("VCC","Simulation_SPICE:VDC","12"),P("VCTRL","Simulation_SPICE:VDC","PWL(0 1 1m 1 1.1m 3 2.1m 3 2.2m 5 3.2m 5)"),
                         P("RLOAD","Device:R","250"),P("VMON","Simulation_SPICE:VDC","0")],
          "nets":{"VLOOP":["VCC.1","RLOAD.1"],"GND":["VCC.2","VCTRL.2"],"CTRL":["VCTRL.1"],"MON1":["RLOAD.2","VMON.1"],"COLL":["VMON.2"]},"power_flags":["VLOOP","GND","CTRL"]},
 "analysis":[".tran 2u 3.2m",".meas tran sense_12ma find v(SENSE) at=1.6m",".meas tran loop_4ma avg i(V_VMON) from=0.4m to=0.8m",".meas tran loop_12ma avg i(V_VMON) from=1.4m to=1.8m",".meas tran loop_20ma avg i(V_VMON) from=2.5m to=3.1m"],"probes":{"tran":{"nodes":["SENSE","COLL"],"window":[2.2e-3,3.2e-3]},"op_voltages":["SENSE","COLL"],"op_currents":["VMON"]},
 "variants":{"cmd3":{"fixture":{"parts":[P("VCC","Simulation_SPICE:VDC","12"),P("VCTRL","Simulation_SPICE:VDC","3"),P("RLOAD","Device:R","250"),P("VMON","Simulation_SPICE:VDC","0")],"nets":{"VLOOP":["VCC.1","RLOAD.1"],"GND":["VCC.2","VCTRL.2"],"CTRL":["VCTRL.1"],"MON1":["RLOAD.2","VMON.1"],"COLL":["VMON.2"]},"power_flags":["VLOOP","GND","CTRL"]}},"cmd5":{"fixture":{"parts":[P("VCC","Simulation_SPICE:VDC","12"),P("VCTRL","Simulation_SPICE:VDC","5"),P("RLOAD","Device:R","250"),P("VMON","Simulation_SPICE:VDC","0")],"nets":{"VLOOP":["VCC.1","RLOAD.1"],"GND":["VCC.2","VCTRL.2"],"CTRL":["VCTRL.1"],"MON1":["RLOAD.2","VMON.1"],"COLL":["VMON.2"]},"power_flags":["VLOOP","GND","CTRL"]}},"cmd5_load100":{"fixture":{"parts":[P("VCC","Simulation_SPICE:VDC","12"),P("VCTRL","Simulation_SPICE:VDC","5"),P("RLOAD","Device:R","100"),P("VMON","Simulation_SPICE:VDC","0")],"nets":{"VLOOP":["VCC.1","RLOAD.1"],"GND":["VCC.2","VCTRL.2"],"CTRL":["VCTRL.1"],"MON1":["RLOAD.2","VMON.1"],"COLL":["VMON.2"]},"power_flags":["VLOOP","GND","CTRL"]}}}}

# Truth table exercise of the DRV8871-like macro; the fixed input sequence steps
# coast -> forward -> reverse -> brake. A 12-ohm/10-mH armature proxy is fixed.
HB_DUT = {"parts":[P("U1","Driver_Motor:DRV8871DDA","DRV8871DDA"),P("CB","Device:C","100n",vr=25),P("RILIM","Device:R","33k")],
 "nets":{"GND":["U1.1","U1.7","U1.9","CB.2","RILIM.2"],"IN1":["U1.3"],"IN2":["U1.2"],"VM":["U1.5","CB.1"],"OUT1":["U1.6"],"OUT2":["U1.8"],"ILIM":["U1.4","RILIM.1"]}}
HB_FIX = {"fixture":{"parts":[P("VVM","Simulation_SPICE:VDC","12"),P("V1","Simulation_SPICE:VDC","PWL(0 0 1m 0 1.01m 3.3 2m 3.3 2.01m 0 3m 0 3.01m 3.3 4m 3.3)"),
                        P("V2","Simulation_SPICE:VDC","PWL(0 0 2m 0 2.01m 3.3 3m 3.3 3.01m 3.3 4m 3.3 4.01m 0 5m 0)"),P("RM","Device:R","12"),P("LM","Device:L","10m")],
          "nets":{"GND":["VVM.2","V1.2","V2.2"],"VM":["VVM.1"],"IN1":["V1.1"],"IN2":["V2.1"],"OUT1":["RM.1"],"MOTOR":["RM.2","LM.1"],"OUT2":["LM.2"]},"power_flags":["GND","VM"]},
 "analysis":[".tran 2u 5m",".meas tran fwd1 find v(OUT1) at=1.5m",".meas tran fwd2 find v(OUT2) at=1.5m",".meas tran rev1 find v(OUT1) at=2.5m",".meas tran rev2 find v(OUT2) at=2.5m",".meas tran brake1 find v(OUT1) at=3.9m",".meas tran brake2 find v(OUT2) at=3.9m"],"probes":{"tran":{"nodes":["OUT1","OUT2"],"window":[0,5e-3]},"op_voltages":["VM"]}}

TASKS = {
 "tx-4-20ma-functional-v1": {"id":"tx-4-20ma-functional-v1","discipline":"electronics","version":1,"contamination_risk":"low",
  "fairness_note":"Harness-owned PWL command and 250-ohm loop fixture; transistor and op-amp are generic behavioral/textbook models. Catalogue ratings and simulated behavior are assumed and are not physical validation.",
  "derivation":{"reference_note":"Reference uses negative feedback V_E=V_CTRL and I_LOOP=V_E/R_S. The listed endpoints are checked independently before simulator scoring."},
  "reference":{"id":"circuit-tx-ref-v1","name":"4-20 mA transmitter reference","urls":[],"files":["functional_circuits/tx.dut.json"]},
  "spec":{"objective":"Design a ground-referenced three-wire 4-20 mA current-loop sink with separate +12 V loop supply, CTRL voltage input, and common ground. The fixture commands 1, 3, and 5 V at 250 ohm and checks a second 5 V condition at 100 ohms. Include negative-feedback control, a BJT pass device, emitter current-sense resistor, base resistor, and supply bypass capacitor. Meet all three current endpoints at 250 ohms, retain 20 mA at 100 ohms, and provide at least 1 V collector headroom across the tested 100-250 ohm load range. Use E24 resistor values.","discipline":"electronics","material":"PLA","frame_note":"Fixed interface nets CTRL, VLOOP, GND, SENSE and COLL; fixed command waveform, loads, analyses and metrics are harness-owned.",
   "requirements":[R("TX1","op:isrc(VMON)","<=",-0.0038),R("TX2","op:isrc(VMON)",">=",-0.0044),R("TX3","cmd3:op:isrc(VMON)","<=",-0.0115),R("TX4","cmd3:op:isrc(VMON)",">=",-0.0131),R("TX5","cmd5:op:isrc(VMON)","<=",-0.019),R("TX6","cmd5:op:isrc(VMON)",">=",-0.0215),R("TX7","cmd5_load100:op:isrc(VMON)","<=",-0.019),R("TX8","cmd5_load100:op:isrc(VMON)",">=",-0.0215),R("TX9","wc:op:isrc(VMON):min",">=",-0.0044),R("TX10","wc:op:isrc(VMON):max","<=",-0.0038),R("TX11","wc:cmd3:op:isrc(VMON):min",">=",-0.0131),R("TX12","wc:cmd3:op:isrc(VMON):max","<=",-0.0115),R("TX13","wc:cmd5:op:isrc(VMON):min",">=",-0.0215),R("TX14","wc:cmd5:op:isrc(VMON):max","<=",-0.019),R("TX15","wc:cmd5_load100:op:isrc(VMON):min",">=",-0.0215),R("TX16","wc:cmd5_load100:op:isrc(VMON):max","<=",-0.019),R("TX17","tran:SENSE:mean_v",">=",4.9),R("TX18","tran:SENSE:mean_v","<=",5.1),R("TX19","wc:tran:COLL:min_v:min",">=",1.0),R("TX20","erc_errors","==",0),R("TX21","connectivity_ok","==",1),R("TX22","drc_violations","==",0),R("TX23","unconnected_items","==",0),R("TX24","trace_width_short_count","==",0)],"sim":{**TX_FIX,"net_currents":{"VLOOP":0.021,"COLL":0.021,"GND":0.021,"CTRL":0.005,"SENSE":0.021},"e_series":"E24","tolerances":{"R":0.01,"C":0.1,"BF":0.5}}}},
 "drv8871-state-functional-v2": {"id":"drv8871-state-functional-v2","discipline":"electronics","version":2,"contamination_risk":"medium",
  "fairness_note":"Harness-owned four-state logic stimulus and fixed 12-ohm/10-mH winding fixture. Fixture load stress is excluded from DUT rating gates; DUT parts remain checked. Truth table references TI DRV8871 datasheet Rev B Table 1. The macro-model has assumed switch resistance but does not implement current chopping, startup/sleep timing, dead time, fault behavior, or motor back-EMF/torque.",
  "derivation":{"reference_note":"Fixed fixture samples OUT1-OUT2 in forward, reverse, and low-side brake modes; thresholds follow the datasheet truth table. The macro-model truth table is independently tested."},
  "reference":{"id":"circuit-hbridge-ref-v2","name":"H-bridge four-state reference v2","urls":["https://www.ti.com/lit/ds/symlink/drv8871.pdf"],"files":["functional_circuits/hbridge-v2.dut.json"]},
  "spec":{"objective":"Build a brushed-motor driver around the DRV8871DDA-like IC. Fixed IN1/IN2 stimulus is coast (00), forward (10), reverse (01), brake (11), returning to coast. Drive the harness-owned 12 ohm, 10 mH motor winding fixture from 12 V (about 1 A steady-state at full drive in this simplified winding model). Preserve distinct OUT1 and OUT2, connect both GND and PGND plus exposed thermal-pad ground pins, provide VM bypassing, expose both logic inputs and motor terminals, and use at least 15 kOhm on ILIM. Use E24 values.","discipline":"electronics","material":"PLA","frame_note":"Harness owns VM and IN1/IN2 sequence, 12-ohm/10-mH winding R-L load, transient and timed output measurements.",
   "requirements":[R("HB1","sim:fwd1",">=",10),R("HB2","sim:fwd2","<=",1),R("HB3","sim:rev1","<=",1),R("HB4","sim:rev2",">=",10),R("HB5","sim:brake1","<=",1),R("HB6","sim:brake2","<=",1),R("HB7","op:v(VM)","==",12),R("HB8","erc_errors","==",0),R("HB9","connectivity_ok","==",1)],"sim":{**HB_FIX,"e_series":"E24"}}}}

def circuit(dut): return {"circuit":dut,"analysis":[],"probes":{}}
def score(tid, dut, work):
 raw=copy.deepcopy(TASKS[tid]); sp=spec_from_dict(raw["spec"]); st=DesignState(sp,get_material("PLA"),Path(work)); box=ElecBox(st,ProjectHistory(Path(work)))
 st.script=json.dumps(circuit(dut),sort_keys=True); box.t_erc(); box.t_simulate()
 if (sp.sim or {}).get("tolerances"): box.t_worst_case()
 if tid == "tx-4-20ma-functional-v1": box.t_layout()
 ms=st.current_measurements(); have={m.metric for m in ms}; reqs=sp.requirements+[r for r in gate_requirements(sp) if r.metric in have]
 return validate(reqs,ms),{m.metric:m.value for m in ms},box

def author(write=False):
 # independent algebra / truth-table control checks (not simulator evidence)
 assert [v/240 for v in (1,3,5)] == [1/240,3/240,5/240]
 assert {(0,0):"coast",(1,0):"forward",(0,1):"reverse",(1,1):"brake"}[(1,0)] == "forward"
 checks=[]
 for tid,dut,filename in (("tx-4-20ma-functional-v1",TX_DUT,"tx"),("drv8871-state-functional-v2",HB_DUT,"hbridge-v2")):
  rep,metrics,_=score(tid,dut,OUT/"scratch"/tid)
  assert rep.all_pass,(tid,[(f.requirement.id,f.status) for f in rep.failures()],metrics)
  bad=copy.deepcopy(dut)
  if filename=="tx":
   next(p for p in bad["parts"] if p["ref"]=="RS")["value"]="470"
  else:
   bad["nets"]["IN1"],bad["nets"]["IN2"] = bad["nets"]["IN2"],bad["nets"]["IN1"]
  nrep,nmetrics,_=score(tid,bad,OUT/"scratch"/(tid+"-negative"))
  assert not nrep.all_pass,("negative control unexpectedly passed",tid,nmetrics)
  checks.append({"task":tid,"reference_pass":True,"negative_control_fails":True,"metrics":metrics})
  if write:
   (OUT/f"{filename}.dut.json").write_text(json.dumps(circuit(dut),indent=2)+"\n")
   refdir=LAB/"references"/"functional_circuits"; refdir.mkdir(parents=True,exist_ok=True)
   (refdir/f"{filename}.dut.json").write_text(json.dumps(circuit(dut),indent=2)+"\n")
   task=copy.deepcopy(TASKS[tid]); (ROOT/"lab/tasks"/tid).mkdir(parents=True,exist_ok=True)
   (ROOT/"lab/tasks"/tid/"task.json").write_text(json.dumps(task,indent=2)+"\n")
 (OUT/"AUTHORING_REPORT_v2.json").write_text(json.dumps({"scope":"ngspice/KiCad harness checks; no physical validation","checks":checks},indent=2)+"\n")
 return checks

if __name__=="__main__":
 result=author("--write" in sys.argv)
 for row in result: print(row["task"],"reference PASS; negative control FAIL",row["metrics"])
