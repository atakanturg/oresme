import json

from oresme.agent.runner import parse_call, run_agent
from oresme.harness.requirements import Requirement
from oresme.harness.spec import ProjectSpec
from oresme.providers.base import Completion


def output_schema(tool, args):
    return json.dumps({"tool": tool, "arguments_json": json.dumps(args)})


class Scripted:
    name = "scripted"

    def __init__(self, replies):
        self.replies = list(replies)
        self.inputs = []

    def available(self):
        return True

    def complete(self, messages):
        self.inputs.append(messages)
        return Completion(self.replies.pop(0), "scripted")


BEAM = "from build123d import *\nresult = Box(10,10,10)\n"


def test_parse_call_output_schema_and_normal_args():
    args = {"script": BEAM, "params": {"wall": 2}}
    assert parse_call(json.dumps({"tool": "set_design", "arguments_json": json.dumps(args)})) == ("set_design", args)
    wrapped = {"output_schema": {"tool": "verify", "arguments_json": "{}"}}
    assert parse_call(json.dumps(wrapped)) == ("verify", {})
    assert parse_call('```tool\n{"tool":"status","args":{}}\n```') == ("status", {})
    assert parse_call(json.dumps({"tool": "verify", "arguments_json": "[]"})) is None
    assert parse_call(json.dumps({"tool": "verify", "arguments_json": "not json"})) is None
    assert parse_call(json.dumps({"tool": "verify", "arguments_json": [1]})) is None


def test_compact_calls_keep_context_bounded_and_log_every_exchange(tmp_path):
    spec = ProjectSpec("valid 10 mm cube", "PLA", [Requirement("R1", "valid", "is_valid", "==", 1)])
    p = Scripted([output_schema("set_design", {"script": BEAM, "params": {}}),
                  output_schema("verify", {}), output_schema("status", {}), output_schema("finish", {})])
    res = run_agent(spec, p, tmp_path, max_steps=5, compact=True)
    assert res.delivered and res.steps == 4
    assert all(len(turn) == 2 and turn[0].role == "system" and turn[1].role == "user" for turn in p.inputs)
    assert "text completion inside an external Python executor" in p.inputs[0][0].content
    assert "CURRENT DESIGN (complete source):\n" + BEAM in p.inputs[1][1].content
    assert "CURRENT CHECKS:" in p.inputs[2][1].content
    assert "LAST TOOL RESULT:\nResult of status:" in p.inputs[3][1].content
    history = [json.loads(line) for line in (tmp_path / ".oresme/history.jsonl").read_text().splitlines()]
    turns = [entry for entry in history if entry["kind"] == "model_turn"]
    assert len(turns) == 4 and all(len(entry["messages"]) == 2 for entry in turns)
    assert all("tool" in entry["reply"] and "arguments_json" in entry["reply"] for entry in turns)


def test_compact_mode_keeps_stale_measurements_unusable(tmp_path):
    spec = ProjectSpec("valid", "PLA", [Requirement("R1", "mass <= 100 g", "mass_g", "<=", 100, "g")])
    heavy = "from build123d import *\nresult = Box(100,100,100)\n"
    p = Scripted([output_schema("set_design", {"script": BEAM, "params": {}}),
                  output_schema("verify", {}), output_schema("set_design", {"script": heavy, "params": {}}),
                  output_schema("finish", {}), output_schema("finish", {})])
    res = run_agent(spec, p, tmp_path, max_steps=5, compact=True)
    assert not res.delivered
    assert "no current measurement" in (tmp_path / ".oresme/history.jsonl").read_text()
    assert "mass_g" in p.inputs[-1][1].content and "missing current measurement" in p.inputs[-1][1].content


def test_compact_system_is_smaller_than_full_tool_manual(tmp_path):
    from oresme.agent.tools import DOC

    spec = ProjectSpec("valid", "PLA", [])
    p = Scripted([output_schema("finish", {})])
    run_agent(spec, p, tmp_path, compact=True, max_steps=1)
    assert len(p.inputs[0][0].content) < len(DOC)
