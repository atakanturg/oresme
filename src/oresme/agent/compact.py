"""Short external-tool protocol for low-context engineering agents."""
from __future__ import annotations


def compact_docs(spec) -> str:
    return _compact(spec) + (' Playbook tools: concept {criteria,alternatives,chosen,innovation} before any set_*; backer {id,expr,inputs,metric}; weakest {}.' if getattr(spec, 'playbook', None) else '')


def _compact(spec) -> str:
    """Return compact, task-neutral tool guidance for the Oresme JSON API."""
    head = (
        'You are a text completion inside an external Python executor. Tool names are NOT native '
        'Codex tools. Return one raw JSON object {"tool":"NAME","arguments_json":"<JSON object>"}; '
        'no prose or fences. The parent application runs tools; never say unavailable. Edit only the '
        'DUT; fixed fixture sources, loads, refs, analysis, probes, and acceptance cases belong to the '
        'harness. Never add or rename fixture parts. After changes call verify {}; it schedules the '
        'spec-owned analyses/cases and applies the same gates. Check status {}; finish {} is the only '
        'delivery decision and never bypass it.\n'
    )
    if getattr(spec, "discipline", "") == "electronics":
        text = head + (
            'Electronics: set_circuit {circuit,analysis?,probes?}; circuit has parts '
            '[{ref,lib,value,pkg?,vr?}], nets {NET:["REF.PIN",...]}, and optional power_flags / '
            'no_connect. Set pkg and vr as separate fields, never inside value. Assign each pin '
            'to one net or explicit no_connect; do not duplicate pins. Typical pins: Device:R/C/L/D '
            '1,2; Simulation_SPICE:OPAMP 1=+,2=-,3=V+,4=V-,5=out; Transistor_BJT:Q_NPN_EBC and '
            'Q_PNP_EBC 1=E,2=B,3=C.'
        )
        if "DRV8871" in str(getattr(spec, "objective", "")).upper():
            text += ' Driver_Motor:DRV8871DDA pins: 1=GND,2=IN2,3=IN1,4=ILIM,5=VM,6=OUT1,7=PGND,8=OUT2,9=thermal pad.\n'
        else:
            text += '\n'
        return text + 'Use only symbols needed for this DUT. Do not put fixture stimulus, analyses, or target values in the circuit.'

    text = head + (
        'CAD: set_design {script,params}; script is Python using build123d, millimetres, and the '
        'provided parameter dict P; assign the final Shape to result. Give assembly solids stable '
        'meaningful labels. If a motion case exists, declare MECH in the script using labeled '
        'joints: {"joints":[{"name","type":"revolute|prismatic|gear|belt","parent":label|"world",'
        '"child":label,"axis":[x,y,z],"origin":[x,y,z],"range":[lo,hi]}],"drive":{"joint":name}}. '
        'Labels must match solids in result; joint zero is the modeled pose.\n'
    )
    loads = [c.id for c in (getattr(spec, "load_cases", None) or [])]
    motions = [c.id for c in (getattr(spec, "motion_cases", None) or [])]
    optional = ['Optional tune {param,lo,hi,metric,target,tol} for a real script parameter.']
    if loads:
        optional.append('Optional fea {load_case}; available cases: ' + ', '.join(loads) + '.')
    if motions:
        optional.append('Optional mechanism_check {case}; available cases: ' + ', '.join(motions) + '.')
    return text + ' '.join(optional)
