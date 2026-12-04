"""Prompt coach: an adaptive interview that turns a vague request into a complete Brief plus a reusable 'ideal prompt'.

Everything that decides WHAT is asked is deterministic: topics (load, environment, power, process, size, mounting, ...) are scored by a
value-of-information weight that depends on the object class / domain matched in the prompt, topics the prompt already answers are skipped
(regex detectors, the same extraction family as intent.py), and at most MAX_COACH_QUESTIONS survive. A model may only re-phrase the question text
(`rephrase`); it can never add, drop or re-rank a question. Defaults come from defaults.json (domain_default) or a generic table (inferred)."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .intent import Brief, compile_intent, load_defaults, matched_objects, number_in_prompt, prompt_numbers

MAX_COACH_QUESTIONS = 5

# topic -> (label used in the ideal prompt, regex that says the prompt already answers it)
_U = r"(?:mm|cm|m|in|inch|inches|kg|g|lb|lbs|n|kn|v|a|ma|w|mah|c|hz|l|ml|rpm|deg)"
TOPICS: dict[str, tuple[str, str]] = {
    "load": ("Load", r"\bload:|\b(?:holds?|supports?|carr(?:y|ies)|lifts?|payload|weighs?|weight)\b[^.]{0,30}\d|\d+(?:\.\d+)?\s*(?:kg|g|lbs?|kn|n|newtons?)\b"),
    "process": ("Process and material", r"\bprocess and material:|\b(?:print(?:ed)?|3d.?print|fdm|resin|pla|petg|abs|asa|tpu|nylon|cnc|mill(?:ed)?|laser|sheet.?metal|aluminium|aluminum|steel|brass|wood|plywood|acrylic|extrusion|machined|injection)\b"),
    "power": ("Power", r"\bpower:|\b\d+(?:\.\d+)?\s*(?:v|volts?|ma|mah|a|amps?|w|watts?)\b|\b(?:battery|lipo|li-ion|usb|mains|plug|adapter|solar|aa|9v)\b"),
    "environment": ("Environment", r"\benvironment:|\b(?:indoors?|outdoors?|waterproof|water.?resistant|ip\d\d|humid\w*|weather\w*|rain|sun|uv|freezer|hot|outside|garden|car|vehicle|bathroom|kitchen|greenhouse)\b|-?\d+\s*°?\s*c\b"),
    "size": ("Size limit", r"\bsize limit:|\b\d+(?:\.\d+)?\s*(?:x|by|×)\s*\d+|\b\d+(?:\.\d+)?\s*(?:mm|cm|m|in|inch|inches|ft)\b|\b(?:fits? (?:in|on|inside|under)|no bigger than|at most \d+|max(?:imum)? size|pocket)\b"),
    "mounting": ("Mounting", r"\bmounting:|\b(?:screws?|bolts?|m[2-8]\b|wall.?mount\w*|mounted|clamps?|adhesive|glue|magnets?|suction|velcro|zip.?tie|desk edge|standalone|free.?standing|stand on|sits? on|hangs?|hook)\b"),
    "printer": ("Printer bed", r"\bprinter bed:|\b(?:bed|build volume|ender|prusa|bambu|creality|voron|anycubic|elegoo|x1c|mk[34]|\d{3}\s*(?:x|×)\s*\d{3})\b"),
    "tolerance": ("Tolerance", r"\btolerance:|\b(?:tolerance|±|\+/-|clearance|press.?fit|snap.?fit|slip.?fit|interference|loose|tight|precision)\b"),
    "safety": ("Safety", r"\bsafety:|\b(?:safe|safety|fuse|insulat\w+|child\w*|kids?|food.?safe|fire|flame|pinch|sharp|ce\b|ul\b|ip\d\d|pets?|elderly|no mains)\b"),
    "quantity": ("Quantity", r"\bquantity:|\b(?:one[- ]off|prototype|batch|production|\d+\s*(?:pcs|pieces|units|off|copies)|mass.?produc\w+)\b"),
    "budget": ("Budget", r"\bbudget:|[$€£]\s*\d|\b(?:cheap(?:est)?|low.?cost|budget|under \d+|costs? less)\b"),
    "duty": ("Runtime", r"\bruntime:|\b(?:lasts?|runtime|run time|autonomy|per day|a day|every \d+|hours?|days?|months?|weeks?|cycles|24/7|continuous(?:ly)?|duty)\b"),
    "dof": ("Degrees of freedom", r"\bdegrees of freedom:|\b\d+\s*[- ]?(?:dof|axes|axis|joints?|degrees? of freedom)\b|\b(?:\d+|one|two|three|four|five|six)[- ]axis\b"),
    "actuator": ("Actuators", r"\bactuators:|\b(?:servos?|steppers?|stepper motors?|bldc|brushless|dc gear ?motors?|gearmotors?|nema\s?\d+|dynamixel|harmonic|pneumatic|hydraulic|linear actuators?)\b"),
    "scope": ("Scope", r"\bscope:|\b(?:walk(?:s|ing)?|gait|balance|stand(?:s|ing)? still|static pose|articulation[- ]only|motion only|kinematic(?:s)?|simulation only|physical build|hardware)\b"),
    "controls": ("Interface", r"\binterface:|\b(?:wifi|wi-fi|bluetooth|ble|display|screen|oled|lcd|button|knob|app|remote|led indicator|buzzer|mqtt|serial|switch)\b"),
}
BASE_WEIGHT = {"load": 10, "power": 9, "process": 8, "safety": 7, "environment": 7, "size": 7, "mounting": 6, "duty": 6, "printer": 6,
               "tolerance": 5, "controls": 4, "dof": 8, "actuator": 8, "scope": 9, "quantity": 3, "budget": 3}

_WHY = {
    "load": "It sets thickness, material and fastener size; it is the biggest single driver of whether the part breaks.",
    "process": "It decides what shapes are possible, how strong and how heat-tolerant the part is, and how it is made.",
    "power": "Voltage, current and source set every component choice (regulator, wire gauge, battery size).",
    "environment": "Outdoor, wet, hot or cold use changes the material, the sealing and the electronics rating.",
    "size": "A size limit prevents a design that is correct but does not fit where you want it.",
    "mounting": "How it attaches sets hole size and position, edge distances and the force on the fasteners.",
    "printer": "A part bigger than your printer bed has to be split into pieces; the bed size sets the limit.",
    "tolerance": "Tight fits need test prints or machining allowances; loose fits can be designed once.",
    "safety": "Mains voltage, batteries, heat, moving parts or children/pets add protective features and checks.",
    "quantity": "One-off prototypes and batches are made differently (printing vs. moulds/CNC) and cost differently.",
    "budget": "Budget decides between cheap-and-chunky and optimised-and-expensive parts.",
    "duty": "Battery life or duty cycle sets battery capacity, sleep strategy and cooling.",
    "controls": "How you interact with it (buttons, display, wifi) adds electronics, openings and firmware work.",
    "dof": "Each joint adds an actuator, a bearing, wiring and gravity torque on the joints before it; the count drives cost and complexity more than anything else.",
    "actuator": "Servos, steppers and BLDC drives differ in torque, backlash, size and driver electronics; the choice sets joint size, power and what can be printed.",
    "scope": "Walking needs balance control and ground-contact modelling; a posable or articulated model needs only geometry and joint limits. These are very different projects.",
}
_TRADEOFF = {
    "load": "More load needs thicker or more material (heavier, slower to print, costlier). Asking for 'strong' without a number gives either a flimsy or a bulky part.",
    "process": "3D printing: cheap, any shape, weaker across layers, PLA softens near 55 C, PETG is tougher and handles ~70 C. CNC or sheet metal: stronger and precise, but costs more and shapes are restricted.",
    "power": "Mains/USB gives unlimited runtime but needs an adapter and safety care; batteries make it portable but limit runtime and add charging and protection circuits.",
    "environment": "Outdoor use means sealing, UV-stable material and wider temperature margins, which cost size, money and print time.",
    "size": "Smaller is neater but leaves less room for walls, fasteners and wiring; every millimetre of room you give is strength and easier assembly.",
    "mounting": "Screws are the strongest and most reusable; adhesive and magnets are tool-free but carry less and can fail.",
    "printer": "A smaller bed forces split parts with joints (extra weak spots); a bigger bed allows one stiff piece.",
    "tolerance": "Looser fits are forgiving of printer variation; tighter fits feel better but may need sanding or a test print.",
    "safety": "Added protection (fuse, insulation, rounded edges) costs a little space but is what makes it safe to leave unattended.",
    "quantity": "For 1-5 pieces print or machine them; beyond ~100 pieces the design should change to suit moulding or stamping.",
    "budget": "A low budget favours simple shapes and cheap parts; higher budgets allow metal, sensors, and finishing.",
    "duty": "Longer runtime means a bigger battery and low-power design; continuous duty needs cooling margin.",
    "controls": "More features (wifi, display) add parts, power draw and code; a bare device is simpler and more reliable.",
    "dof": "More joints give more reach and dexterity but weaker, heavier, costlier links; 4-6 DOF covers most desktop arms, a biped leg needs about 6 per side.",
    "actuator": "Hobby servos: cheap and simple, limited torque, backlash. Steppers: precise but heavy and no feedback. BLDC with gearbox: strong and smooth but needs drivers and costs most.",
    "scope": "Articulated-motion-only is achievable with geometry, kinematics and limit checks. Walking or balance claims need contact simulation and a real controller, which this tool does not provide.",
}
_GENERIC_DEFAULT = {
    "load": ("1 kg static, with a 2x safety margin", "inferred"),
    "process": ("3D printed in PETG, 0.4 mm nozzle, no supports where possible", "inferred"),
    "power": ("5 V from a USB charger", "inferred"),
    "environment": ("indoor, room temperature, dry", "inferred"),
    "size": ("no hard limit; keep it hand-sized (under 150 mm)", "inferred"),
    "mounting": ("two M4 screws into a flat wall or surface", "inferred"),
    "printer": ("220 x 220 x 250 mm bed (typical hobby printer)", "inferred"),
    "tolerance": ("0.2 mm clearance on fits (typical FDM)", "inferred"),
    "safety": ("hobby use, no mains voltage, no small children unsupervised", "inferred"),
    "quantity": ("one prototype", "inferred"),
    "budget": ("hobby budget, under 30 USD in parts", "inferred"),
    "duty": ("runs about a month on one charge or continuously on USB", "inferred"),
    "controls": ("no display; one button and one status LED", "inferred"),
    "dof": ("4 powered DOF (base yaw, shoulder, elbow, wrist pitch) plus a gripper; count only powered joints", "inferred"),
    "actuator": ("hobby servos (metal gear, ~20 kg.cm class) at the joints; steppers or BLDC only where the torque screen demands it", "inferred"),
    "scope": ("articulated model only: geometry, joint limits, collision-free motion; no walking, balance or hardware control claims", "inferred"),
}
# class-param regex -> topic, used to turn defaults.json values into question defaults ("domain_default")
_PARAM_TOPIC = {"load": r"^(?:load_kg|payload_kg|[a-z_]*mass_g|[a-z_]*mass_kg|force_n|pull_force_n|clamp_force_n|torque_nm)$",
                "power": r"^(?:supply_v|vout_v|vout_max_v|vin_v)$"}
_QTOPIC = [("load", r"\b(?:load|weigh|payload|carry|torque|force|mass)\b"), ("process", r"\b(?:material|filament|process|manufactur\w*|gear material)\b"),
           ("mounting", r"\b(?:mounted|mount|attach\w*|screws?)\b"), ("power", r"\b(?:power|supply|battery|input|voltage|mains)\b"),
           ("environment", r"\b(?:ip rating|outdoor|environment|weather|sun)\b"), ("size", r"\b(?:dimensions?|height|reach|span|profile)\b"),
           ("duty", r"\b(?:runtime|duty|cycle time|cycles)\b"), ("quantity", r"\b(?:quantity)\b")]


@dataclass
class Question:
    topic: str
    question: str
    default: str
    why: str
    tradeoff: str
    voi: float
    source: str                 # "class:<object>" | "generic"
    default_provenance: str     # domain_default | inferred
    default_source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def detected(prompt: str) -> set[str]:
    low = prompt.lower()
    return {t for t, (_, rx) in TOPICS.items() if re.search(rx, low)}


def _flags(prompt: str, objs: list[str], d: dict) -> dict:
    low = prompt.lower()
    discs = {x for o in objs for x in d["objects"][o].get("disciplines", [])}
    elec_words = bool(re.search(r"\b(?:circuit|pcb|schematic|resistor|led|esp32|arduino|sensor|amplifier|regulator|supply|battery|wifi|microcontroller|mcu|firmware|voltage)\b", low))
    mech_words = bool(re.search(r"\b(?:bracket|stand|holder|mount|case|box|hook|shelf|frame|gear|arm|housing|enclosure|plate|clip|hinge|handle|part|print|robot|chassis|organizer|rack|lamp)\b", low))
    printw = bool(re.search(r"\b(?:print\w*|3d|pla|petg|abs|asa|tpu|fdm|filament)\b", low))
    pure_elec = (elec_words or "electronics" in discs) and not mech_words and "mechanical" not in discs
    return {"elec": elec_words or "electronics" in discs, "mech": (mech_words or "mechanical" in discs or not elec_words) and not pure_elec,
            "print": printw or "print" in discs, "pure_elec": pure_elec,
            "power_words": bool(re.search(r"\b(?:motor|led|lamp|sensor|servo|battery|light|wifi|robot|pump|fan|heater|display)\b", low)),
            "robot": bool(re.search(r"\b(?:humanoid|biped|legged|android|exoskeleton|robot(?:ic)? (?:arm|hand|leg|finger)|manipulator|gripper|quadruped)\b", low)),
            "walker": bool(re.search(r"\b(?:humanoid|biped|legged|walking|quadruped|android)\b", low)),
            "danger": bool(re.search(r"\b(?:mains|battery|lipo|li-ion|heater|hot|motor|child\w*|kids?|food|drone|blade|pet|feeder|pump|230|120 ?v)\b", low))}


def _class_param(objs: list[str], d: dict, topic: str) -> tuple[str, str] | None:
    rx = re.compile(_PARAM_TOPIC[topic])
    for o in objs:
        for p, v in d["objects"][o]["params"].items():
            if rx.match(p):
                unit = f" {v['unit']}" if v.get("unit") else ""
                return f"{v['value']:g}{unit} (typical for a {o.replace('_', ' ')})", f"defaults.json:{o}.{p}"
    return None


def _weight(topic: str, fl: dict, objs: list[str], d: dict) -> float:
    w = float(BASE_WEIGHT[topic])
    structural = any(re.match(_PARAM_TOPIC["load"], p) for o in objs for p in d["objects"][o]["params"])
    if topic == "load":
        return w if (structural or (fl["mech"] and not objs)) else (4.0 if fl["mech"] else 0.0)
    if topic == "process":
        if fl["pure_elec"]:
            return 0.0
        return w - (4 if any(d["objects"][o].get("process") for o in objs) else 0)
    if topic == "power":
        return w if (fl["elec"] or fl["power_words"]) else 0.0
    if topic == "environment":
        return w - (1 if fl["pure_elec"] else 0)
    if topic == "size":
        return w - (2 if fl["pure_elec"] else 0)
    if topic == "mounting":
        return w if fl["mech"] and not fl["pure_elec"] else 0.0
    if topic == "printer":
        return w if fl["print"] else 0.0
    if topic == "tolerance":
        return w + (2 if re.search(r"\b(?:fit|snap|lid|slot|bearing|press|hinge|thread|insert|case|enclosure)\w*", " ".join(objs)) or fl["print"] and "case" in objs else 0) if fl["mech"] else 0.0
    if topic in ("dof", "actuator"):
        return w if fl["robot"] else 0.0
    if topic == "scope":
        return w if fl["walker"] else 0.0
    if topic == "safety":
        return w + 2 if fl["danger"] else 2.0
    if topic == "duty":
        return w if (fl["elec"] and fl["power_words"]) else 0.0
    if topic == "controls":
        return w if fl["elec"] else 0.0
    return w


def _generic_default(topic: str, objs: list[str], d: dict, fl: dict) -> tuple[str, str, str]:
    """(default text, provenance, source)"""
    if topic in _PARAM_TOPIC:
        hit = _class_param(objs, d, topic)
        if hit:
            return hit[0], "domain_default", hit[1]
    if topic == "process" and not fl["print"] and fl["mech"]:
        pr = next((d["objects"][o]["process"] for o in objs if d["objects"][o].get("process")), "")
        if pr:
            return f"{pr.replace('_', ' ')}, 2 mm aluminium", "domain_default", f"defaults.json:{objs[0]}.process"
    if topic == "load" and fl["robot"] and not _class_param(objs, d, topic):
        return "300 g payload at the hand or end effector, plus the arm's own mass", "inferred", ""
    if topic == "process" and fl["robot"]:
        return "links 3D printed in PETG, with machined or bought metal shafts, bearings and horns where torque is high", "inferred", ""
    t, prov = _GENERIC_DEFAULT[topic]
    return t, prov, ""


def scope_limits(prompt: str) -> list[str]:
    """Honest limits of what Oresme can verify for this kind of request (shown with the questions and in the brief)."""
    low = prompt.lower()
    out: list[str] = []
    if re.search(r"\b(?:humanoid|biped|legged|walking|quadruped|android)\b", low):
        out += ["Oresme can model articulated geometry, joint limits, collision-free motion and static gravity-torque screens. It does NOT simulate ground contact, balance or a walking gait, so a walking robot cannot be claimed verified.",
                "Actuators are placeholders until chosen from current datasheets; mass, COM and torque figures are estimates until the real parts are weighed."]
    if re.search(r"\b(?:robot(?:ic)? (?:arm|hand|leg)|manipulator|humanoid|biped|gripper)\b", low):
        out += ["Nothing here proves hardware safety: wiring, power, thermal duty, E-stop and watchdogs need physical review and bench testing."]
    if re.search(r"\b(?:mains|230 ?v|120 ?v)\b", low):
        out += ["Mains-voltage designs need a qualified review; software checks do not certify electrical safety."]
    return out


def _question_text(topic: str, objs: list[str], robot: bool = False) -> str:
    what = objs[0].replace("_", " ") if objs else "it"
    if topic == "load" and robot:
        return "What payload must the hand or end effector carry?"
    if topic == "process" and robot:
        return "Should the links be 3D printed or machined (and which parts must be metal)?"
    return {"load": f"How much weight or force must the {what} carry or resist?",
            "process": "How will it be made, and from what material?",
            "power": "What powers it (voltage and source), and how much current does it draw?",
            "environment": "Where will it live: indoors or outdoors, wet, hot or cold?",
            "size": "Is there a maximum size, or a space it must fit in?",
            "mounting": "How does it attach to its surroundings (screws, adhesive, clamp, free-standing)?",
            "printer": "What is your 3D printer's bed size?",
            "tolerance": "How tight do mating parts need to fit?",
            "safety": "Are there safety concerns (mains voltage, battery, heat, moving parts, children or pets)?",
            "quantity": "How many do you need?",
            "budget": "Is there a budget for parts or manufacturing?",
            "duty": "How long must it run (per charge, per day, or in total life)?",
            "dof": "How many powered joints (degrees of freedom) should it have?",
            "actuator": "What kind of actuator drives the joints (hobby servo, stepper, BLDC with gearbox)?",
            "scope": "What must it actually do: walk and balance, or only move its joints through poses (articulation only)?",
            "controls": "How do you want to control it or read its state (button, display, wifi, app)?"}[topic]


def plan_questions(prompt: str, max_q: int = MAX_COACH_QUESTIONS) -> list[Question]:
    """Deterministic: relevant topics ranked by value of information, minus those the prompt already answers, capped at max_q."""
    max_q = max(0, min(int(max_q), MAX_COACH_QUESTIONS))
    d = load_defaults()
    objs = matched_objects(prompt, d)
    fl = _flags(prompt, objs, d)
    have = detected(prompt)
    cands: list[Question] = []
    seen_topics: set[str] = set()
    for o in objs:   # class-specific questions from defaults.json beat the generic wording for the same topic
        for i, q in enumerate(d["objects"][o].get("questions", [])):
            topic = next((t for t, rx in _QTOPIC if re.search(rx, q["question"].lower())), f"class:{o}:{i}")
            if topic in have or topic in seen_topics:
                continue
            seen_topics.add(topic)
            w = BASE_WEIGHT.get(topic, 6) + 1.5   # the class author flagged it as design-changing
            cands.append(Question(topic, q["question"], q["default"], q.get("why") or _WHY.get(topic, ""), _TRADEOFF.get(topic, ""), w,
                                  f"class:{o}", "domain_default", f"defaults.json:{o}.questions"))
    for t in BASE_WEIGHT:
        if t in have or t in seen_topics:
            continue
        w = _weight(t, fl, objs, d)
        if w < 3:
            continue
        dflt, prov, src = _generic_default(t, objs, d, fl)
        cands.append(Question(t, _question_text(t, objs, fl["robot"]), dflt, _WHY[t], _TRADEOFF[t], w, "generic", prov, src))
    cands.sort(key=lambda q: (-q.voi, list(BASE_WEIGHT).index(q.topic) if q.topic in BASE_WEIGHT else 99, q.question))
    return cands[:max_q]


def relevant_topics(prompt: str) -> dict[str, float]:
    """All topics that matter for this prompt with their weights (answered or not); used by prompt_quality."""
    d = load_defaults()
    objs = matched_objects(prompt, d)
    fl = _flags(prompt, objs, d)
    return {t: w for t in BASE_WEIGHT if (w := _weight(t, fl, objs, d)) >= 3}


def rephrase(questions: list[Question], provider) -> list[Question]:
    """Optional: ask a model to re-word the question text only. Selection, order, defaults and counts are untouched; bad replies are ignored."""
    from oresme.providers.base import Message
    try:
        reply = provider.complete([Message("system", 'Rewrite each question in friendly plain language for a beginner, same meaning, one sentence. Reply ONLY a JSON list of strings, same length and order.'),
                                   Message("user", json.dumps([q.question for q in questions]))]).text
        m = re.search(r"\[.*\]", reply, re.S)
        new = json.loads(m.group(0)) if m else []
    except Exception:
        return questions
    if not (isinstance(new, list) and len(new) == len(questions) and all(isinstance(x, str) and 5 < len(x) < 240 for x in new)):
        return questions
    for q, t in zip(questions, new):
        q.question = " ".join(t.split())
    return questions


@dataclass
class CoachResult:
    prompt: str
    questions: list[Question]
    answers: list[dict]                  # {topic, question, answer, source: user|default, provenance}
    brief: Brief
    ideal_prompt: str
    quality_before: dict = field(default_factory=dict)
    quality_after: dict = field(default_factory=dict)
    scope_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"prompt": self.prompt, "questions": [q.to_dict() for q in self.questions], "answers": self.answers, "ideal_prompt": self.ideal_prompt,
                "quality_before": self.quality_before, "quality_after": self.quality_after, "scope_notes": self.scope_notes, "brief": self.brief.to_dict()}


def _lookup(answers: dict, q: Question) -> str | None:
    for k in (q.topic, q.question):
        v = answers.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def ideal_prompt(prompt: str, answers: list[dict]) -> str:
    parts = [prompt.strip().rstrip(".")]
    clauses = []
    for a in answers:
        label = TOPICS[a["topic"]][0] if a["topic"] in TOPICS else a["question"].rstrip("?")
        clauses.append(f"{label}: {a['answer'].rstrip('.')}.")
    return ". ".join(parts) + ". " + " ".join(clauses) if clauses else parts[0] + "."


def build_brief(prompt: str, questions: list[Question], answers: list[dict], provider=None) -> Brief:
    """User-stated answers are fed to the compiler as part of the request (so numbers become user_stated cases); accepted defaults stay
    labelled domain_default/inferred and are never promoted to user_stated."""
    user_txt = " ".join(f"{a['answer']}." for a in answers if a["source"] == "user")
    b = compile_intent(prompt + (". " + user_txt if user_txt else ""), provider)
    b.prompt = prompt
    qs = {q.topic: q for q in questions}
    for a in answers:
        q = qs[a["topic"]]
        b.answers.append({"question": a["question"], "answer": a["answer"], "source": a["source"]})
        label = TOPICS[a["topic"]][0] if a["topic"] in TOPICS else a["question"].rstrip("?")
        req = {"id": f"B{len(b.requirements) + 1}", "text": f"{label}: {a['answer']}", "provenance": "user_stated" if a["source"] == "user" else q.default_provenance}
        if a["source"] != "user":
            if q.default_provenance == "domain_default":
                req["source"] = q.default_source or "coach default"
            else:
                req["rationale"] = "typical hobby-scale default chosen by the coach; you did not specify it"
                b.assumptions.append(f"{label}: {a['answer']} (inferred default, not asked or not answered)")
        b.requirements.append(req)
    b.open_questions = []
    for n in scope_limits(prompt):
        b.risks.append("Scope limit: " + n)
    return b


def run_coach(prompt: str, answers: dict | None = None, use_defaults: bool = False, ask=None, provider=None, max_q: int = MAX_COACH_QUESTIONS,
              on_event=None) -> CoachResult:
    """answers: {topic-or-question: text}. ask(question_text)->str for interactive use (Enter accepts the default). Otherwise defaults fill gaps."""
    from .prompt_quality import prompt_quality
    qs = plan_questions(prompt, max_q)
    if provider is not None and qs:
        qs = rephrase(qs, provider)
    answers = answers or {}
    out: list[dict] = []
    for q in qs:
        given = _lookup(answers, q)
        if given is None and ask is not None and not use_defaults:
            a = ask(f"{q.question}\n  why: {q.why}\n  trade-off: {q.tradeoff}\n  default: {q.default}  [Enter = accept] > ").strip()
            given = None if a.lower() in ("", "y", "yes") else a
        ans, src = (given, "user") if given else (q.default, "default")
        out.append({"topic": q.topic, "question": q.question, "answer": ans, "source": src, "provenance": "user_stated" if src == "user" else q.default_provenance})
        if on_event:
            on_event(f"  {q.topic}: {ans} [{src}]")
    brief = build_brief(prompt, qs, out, provider)
    ideal = ideal_prompt(prompt, out)
    return CoachResult(prompt, qs, out, brief, ideal, prompt_quality(prompt), prompt_quality(ideal), scope_limits(prompt))
