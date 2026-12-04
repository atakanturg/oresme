import json
from pathlib import Path

import pytest

from oresme.lab import run_lowtier
from oresme.lab.contamination import sha256_tree
from oresme.providers.base import Completion


class FakeProvider:
    name = "codex"
    model = "gpt-6-luna"
    effort = "low"
    isolated = True
    activity = []

    def __init__(self, text):
        self.text = text
        self.calls = []

    def complete(self, messages):
        self.calls.append({"usage": {"input_tokens": 100, "cached_input_tokens": 20,
                                     "output_tokens": 15, "reasoning_tokens": 5},
                           "events": [{"type": "item.completed", "item": {"type": "agent_message", "text": self.text}}]})
        return Completion(self.text, "codex", self.model, self.calls[-1])


def test_raw_arm_saves_artifact_usage_transcript_and_registry(tmp_path, monkeypatch):
    task = run_lowtier.load_task_file(Path("lab/tasks/tx-4-20ma-functional-v1/task.json"))
    circuit = '{"parts":[],"nets":{},"power_flags":[]}'
    fake = FakeProvider(json.dumps({"artifact": circuit}))
    class PassingCard:
        def __init__(self):
            self.all_pass = True
            self.passes = {"R1": True}
    monkeypatch.setattr(run_lowtier.pipeline, "_score_built", lambda *args: (PassingCard(), []))

    result = run_lowtier.run_arm(task, "raw", tmp_path, provider=fake)

    assert result["model_requested"] == "gpt-6-luna"
    assert result["provider_model_configured"] == "gpt-6-luna"
    assert result["model_server_reported"] is None
    assert result["artifact_produced"] and result["gate_delivered"] and result["independently_passed"]
    assert result["eligible"] and not result["harness_source_changed"]
    assert result["usage"] == {"input_tokens": 100, "cached_input_tokens": 20, "output_tokens": 15,
                               "reasoning_tokens": 5, "total_tokens": 115}
    arm_dir = tmp_path / f"{task.id}-raw"
    artifact = arm_dir / "deliverable/design.json"
    assert json.loads(artifact.read_text())["circuit"] == {"parts": [], "nets": {}, "power_flags": []}
    assert json.loads((arm_dir / "provider_calls.json").read_text()) == fake.calls
    assert json.loads((tmp_path / "registry.jsonl").read_text())["arm"] == "raw"
    with pytest.raises(FileExistsError):
        run_lowtier.run_arm(task, "raw", tmp_path, provider=fake)


def test_token_aggregation_accepts_missing_usage_fields():
    assert run_lowtier._usage_totals([{"usage": {"input_tokens": 4}}, {"usage": {"output_tokens": 3}}]) == {
        "input_tokens": 4, "cached_input_tokens": 0, "output_tokens": 3,
        "reasoning_tokens": 0, "total_tokens": 7}


def test_tree_hash_ignores_bytecode_and_test_caches_but_tracks_source_and_data(tmp_path):
    source = tmp_path / "module.py"
    source.write_text("value = 1\n")
    data = tmp_path / "table.json"
    data.write_text('{"x":1}')
    initial = sha256_tree(tmp_path)
    cache = tmp_path / "__pycache__"
    cache.mkdir()
    (cache / "module.cpython-311.pyc").write_bytes(b"runtime bytecode")
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / ".pytest_cache" / "state").write_text("runtime cache")
    assert sha256_tree(tmp_path) == initial
    data.write_text('{"x":2}')
    assert sha256_tree(tmp_path) != initial
    changed_data = sha256_tree(tmp_path)
    source.write_text("value = 2\n")
    assert sha256_tree(tmp_path) != changed_data


def test_load_task_file_resolves_fixture_paths():
    task = run_lowtier.load_task_file(Path("lab/tasks/led-lamp-v1/task.json"))
    assert Path(task.spec.fixtures[0]["step"]).is_absolute()


def test_audit_command_and_source_change_make_run_ineligible(tmp_path, monkeypatch):
    task = run_lowtier.load_task_file(Path("lab/tasks/tx-4-20ma-functional-v1/task.json"))
    fake = FakeProvider(json.dumps({"artifact": '{"parts":[],"nets":{},"power_flags":[]}'}))
    fake.activity = ["ls"]
    class PassingCard:
        def __init__(self):
            self.all_pass = True
            self.passes = {"R1": True}
    monkeypatch.setattr(run_lowtier.pipeline, "_score_built", lambda *args: (PassingCard(), []))
    # Use a local counter without mutating source files.
    run_lowtier._sha_calls = 0
    def changing_hash(path):
        run_lowtier._sha_calls += 1
        return "before" if run_lowtier._sha_calls == 1 else "after"
    monkeypatch.setattr(run_lowtier, "sha256_tree", changing_hash)

    result = run_lowtier.run_arm(task, "raw", tmp_path, provider=fake)
    assert result["artifact_produced"]
    assert not result["eligible"]
    assert result["harness_source_changed"]
    assert "contamination audit failed" in result["eligibility_notes"]
    del run_lowtier._sha_calls


def test_unscorable_artifact_is_separate_from_design_error(tmp_path, monkeypatch):
    task = run_lowtier.load_task_file(Path("lab/tasks/tx-4-20ma-functional-v1/task.json"))
    fake = FakeProvider(json.dumps({"artifact": '{"parts":[],"nets":{},"power_flags":[]}'}))
    class Unscorable:
        def __init__(self):
            self.all_pass = False
            self.passes = {}
            self.notes = ["UNSCORABLE: circuit parse failed"]
    monkeypatch.setattr(run_lowtier.pipeline, "_score_built", lambda *args: (Unscorable(), []))
    result = run_lowtier.run_arm(task, "raw", tmp_path, provider=fake)
    assert result["artifact_produced"]
    assert result["design_error"] is None
    assert result["candidate_artifact_error"] == "UNSCORABLE: circuit parse failed"
    assert result["scorer_error"] is None
    assert not result["eligible"]


def test_compact_harness_budget_stop_preserves_partial_candidate(tmp_path, monkeypatch):
    task = run_lowtier.load_task_file(Path("lab/tasks/tx-4-20ma-functional-v1/task.json"))
    class OneToolProvider(FakeProvider):
        def complete(self, messages):
            tool = json.dumps({"tool": "set_circuit", "arguments_json": json.dumps({"circuit": {"parts": [], "nets": {}}})})
            self.calls.append({"usage": {"input_tokens": 100}, "events": []})
            return Completion(tool, "codex", self.model, self.calls[-1])
    fake = OneToolProvider("")
    class FailedCard:
        def __init__(self):
            self.all_pass = False
            self.passes = {}
            self.notes = []
    monkeypatch.setattr(run_lowtier.pipeline, "_score_built", lambda *args: (FailedCard(), []))

    result = run_lowtier.run_arm(task, "harness", tmp_path, provider=fake, max_steps=8, max_input_tokens=100)

    assert result["context_mode"] == "compact_external_executor"
    assert result["schema_mode"] == "tool_arguments_json"
    assert result["budget_error"] and result["provider_error"] is None
    assert result["artifact_produced"] and not result["gate_delivered"] and not result["eligible"]


def test_runner_configures_raw_codex_schema_and_live_trace(tmp_path, monkeypatch):
    task = run_lowtier.load_task_file(Path("lab/tasks/tx-4-20ma-functional-v1/task.json"))
    fake = FakeProvider(json.dumps({"artifact": '{"parts":[],"nets":{},"power_flags":[]}'}))
    captured = {}
    def factory(*args, **kwargs):
        captured.update(kwargs)
        return fake
    monkeypatch.setattr(run_lowtier, "get_provider", factory)
    class PassingCard:
        def __init__(self):
            self.all_pass = True
            self.passes = {}
    monkeypatch.setattr(run_lowtier.pipeline, "_score_built", lambda *args: (PassingCard(), []))

    run_lowtier.run_arm(task, "raw", tmp_path)

    assert captured["output_schema"] == run_lowtier.codex.LOWTIER_ARTIFACT_SCHEMA
    assert captured["trace_path"] == tmp_path / f"{task.id}-raw" / "provider_calls.live.json"


def test_independent_scoring_refuses_agent_selected_material_sidecar(tmp_path):
    task = run_lowtier.load_task_file(Path("lab/tasks/led-lamp-v1/task.json"))
    task.spec.agent_chooses_material = {"base": ["PLA", "PETG"]}
    artifact = tmp_path / "deliverable" / "design.step"
    artifact.parent.mkdir()
    artifact.write_bytes(b"placeholder")
    (artifact.parent / "materials.json").write_text(json.dumps({"default": "PETG", "parts": {"base": "PLA"}}))
    assert run_lowtier._unsupported_material_choices(task, artifact) == ["base: PLA (scorer only applies PETG)"]
