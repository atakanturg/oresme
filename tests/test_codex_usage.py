import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from oresme.providers import codex
from oresme.providers.base import Message, ProviderError


def test_codex_json_usage_and_event_transcript_preserved(monkeypatch, tmp_path):
    events = [
        {"type": "item.started", "item": {"type": "command_execution", "command": "echo audited"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "hello"}},
        {"type": "turn.completed", "usage": {"input_tokens": 40, "cached_input_tokens": 12,
                                                "output_tokens": 8, "reasoning_tokens": 3}},
    ]
    monkeypatch.setattr(codex.tempfile, "TemporaryDirectory", lambda: nullcontext(str(tmp_path)))
    monkeypatch.setattr(codex.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)), stderr=""))

    p = codex.CodexProvider(isolated=True, model="gpt-6-luna")
    result = p.complete([Message("user", "hi")])

    assert result.text == "hello"
    assert result.raw["usage"] == events[-1]["usage"]
    assert result.raw["events"] == events
    assert p.calls == [result.raw]
    assert p.activity == ["echo audited"]
    assert p.isolated is False


def test_codex_nonisolated_also_uses_json_for_accounting(monkeypatch, tmp_path):
    payload = {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 4}}
    monkeypatch.setattr(codex.tempfile, "TemporaryDirectory", lambda: nullcontext(str(tmp_path)))
    captured = {}

    def run(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(codex.subprocess, "run", run)
    p = codex.CodexProvider(isolated=False)
    result = p.complete([Message("user", "hi")])
    assert "--json" in captured["args"]
    assert result.raw["usage"]["input_tokens"] == 10
    assert p.calls[0]["usage"]["output_tokens"] == 4


def test_codex_errors_are_bounded(monkeypatch, tmp_path):
    monkeypatch.setattr(codex.tempfile, "TemporaryDirectory", lambda: nullcontext(str(tmp_path)))
    monkeypatch.setattr(codex.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="x" * 5000))
    p = codex.CodexProvider()
    with pytest.raises(ProviderError) as exc:
        p.complete([Message("user", "hi")])
    assert len(str(exc.value)) == 4000
    assert len(p.calls[-1]["error"]) == 4000


def test_codex_ignores_valid_json_scalars_in_event_stream(monkeypatch, tmp_path):
    monkeypatch.setattr(codex.tempfile, "TemporaryDirectory", lambda: nullcontext(str(tmp_path)))
    event = {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}
    stdout = "null\n[]\n" + json.dumps(event)
    monkeypatch.setattr(codex.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=stdout, stderr=""))
    result = codex.CodexProvider().complete([Message("user", "hi")])
    assert result.text == "ok"
    assert result.raw["events"] == [event]


def test_codex_output_schema_is_written_for_cli_and_removed_after_call(monkeypatch, tmp_path):
    captured = {}
    event = {"type": "item.completed", "item": {"type": "agent_message", "text": '{"tool":"verify","arguments_json":"{}"}'}}

    def run(args, **kwargs):
        schema_path = args[args.index("--output-schema") + 1]
        captured["schema_path"] = schema_path
        captured["schema"] = json.loads(open(schema_path).read())
        captured["cmd"] = args
        return SimpleNamespace(returncode=0, stdout=json.dumps(event), stderr="")

    monkeypatch.setattr(codex.subprocess, "run", run)
    trace = tmp_path / "trace" / "calls.json"
    p = codex.CodexProvider(output_schema=codex.LOWTIER_TOOL_SCHEMA, trace_path=trace)
    result = p.complete([Message("user", "only tool and JSON arguments")])
    assert result.text == event["item"]["text"]
    assert captured["schema"] == codex.LOWTIER_TOOL_SCHEMA
    assert "--output-schema" in captured["cmd"]
    assert not Path(captured["schema_path"]).exists()
    assert json.loads(trace.read_text()) == p.calls


def test_codex_schema_cli_failure_propagates_and_checkpoints(monkeypatch, tmp_path):
    monkeypatch.setattr(codex.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=2, stdout="", stderr="schema rejected"))
    trace = tmp_path / "calls.json"
    p = codex.CodexProvider(output_schema=codex.LOWTIER_TOOL_SCHEMA, trace_path=trace)
    with pytest.raises(ProviderError, match="schema rejected"):
        p.complete([Message("user", "request")])
    records = json.loads(trace.read_text())
    assert records == p.calls and records[0]["error"] == "schema rejected"


def test_codex_does_not_accept_unstructured_response_when_schema_requested(monkeypatch, tmp_path):
    event = {"type": "item.completed", "item": {"type": "agent_message", "text": "try a tool now"}}
    monkeypatch.setattr(codex.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(event), stderr=""))
    p = codex.CodexProvider(output_schema=codex.LOWTIER_TOOL_SCHEMA, trace_path=tmp_path / "calls.json")
    with pytest.raises(ProviderError, match="expected JSON"):
        p.complete([Message("user", "request")])
    assert p.calls[0]["error"].endswith("expected JSON")
