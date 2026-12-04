"""Uses the user's own authenticated `codex` CLI via `codex exec`.
Oresme never reads or stores Codex/ChatGPT credentials.

isolated=True: runs from an empty throwaway directory with --json events. Codex cannot be stripped of its shell tool, so
isolation is AUDITED rather than enforced: every command it ran is kept in `activity` for the contamination audit, and the
run only counts as isolated if it executed no commands."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .base import Completion, Message, ProviderError, register


LOWTIER_TOOL_SCHEMA = {
    "type": "object",
    "properties": {"tool": {"type": "string"}, "arguments_json": {"type": "string"}},
    "required": ["tool", "arguments_json"],
    "additionalProperties": False,
}
LOWTIER_ARTIFACT_SCHEMA = {
    "type": "object",
    "properties": {"artifact": {"type": "string"}},
    "required": ["artifact"],
    "additionalProperties": False,
}


@register("codex")
class CodexProvider:
    def __init__(self, binary: str = "codex", model: str | None = None, timeout: float = 600, isolated: bool = False,
                 output_schema: dict | None = None, trace_path: str | Path | None = None):
        self.binary, self.timeout, self.isolated_requested = binary, timeout, isolated
        self.output_schema = output_schema
        self.trace_path = Path(trace_path).expanduser() if trace_path is not None else None
        self.model = model or os.environ.get("ORESME_CODEX_MODEL")           # e.g. gpt-5.6-sol; else the user's codex default
        self.effort = os.environ.get("ORESME_CODEX_EFFORT")                    # e.g. low: cheaper runs for lab/test traffic
        self.activity: list[str] = []      # shell commands the model executed (audit trail)
        self.calls: list[dict] = []         # per-call usage and event transcript, for experiment accounting

    @property
    def isolated(self) -> bool:
        return self.isolated_requested and not self.activity

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def complete(self, messages: list[Message]) -> Completion:
        prompt = "\n\n".join(f"[{m.role}]\n{m.content}" for m in messages)
        cmd = [self.binary, "exec", "--skip-git-repo-check", "--sandbox", "read-only"]
        if self.model:
            cmd += ["--model", self.model]
        if self.effort:
            cmd += ["-c", f'model_reasoning_effort="{self.effort}"']
        cmd += ["--json"]
        try:
            with tempfile.TemporaryDirectory() as empty:
                if self.output_schema is not None:
                    schema_path = Path(empty) / "output-schema.json"
                    schema_path.write_text(json.dumps(self.output_schema))
                    cmd += ["--output-schema", str(schema_path)]
                cmd += ["-"]
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout,
                                      cwd=empty if self.isolated_requested else None)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.calls.append({"error": _clip(str(e)), "events": []})
            self._checkpoint()
            raise ProviderError(_clip(str(e))) from e
        if proc.returncode != 0:
            detail = _clip(proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}")
            self.calls.append({"error": detail, "events": []})
            self._checkpoint()
            raise ProviderError(detail)
        text = ""
        events: list[dict] = []
        usage: dict = {}
        for line in proc.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            events.append(ev)
            if ev.get("type") == "turn.completed":
                usage = _usage(ev.get("usage") or ev.get("turn", {}).get("usage") or {})
            item = ev.get("item") or {}
            if ev.get("type") == "item.completed" and item.get("type") == "agent_message":
                text = item.get("text", text)
            elif ev.get("type") == "item.started" and item.get("type") == "command_execution":
                self.activity.append(item.get("command", ""))
        if not events:
            # Compatibility with older/fake CLI builds that ignore --json.
            text = proc.stdout.strip()
        record = {"usage": usage, "events": events}
        if self.output_schema is not None:
            error = _schema_error(text.strip(), self.output_schema)
            if error:
                record["error"] = error
                self.calls.append(record)
                self._checkpoint()
                raise ProviderError(error)
        self.calls.append(record)
        self._checkpoint()
        return Completion(text=text.strip(), provider=self.name, model=self.model, raw=record)

    def _checkpoint(self) -> None:
        if self.trace_path is not None:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            self.trace_path.write_text(json.dumps(self.calls, indent=2))


def _clip(value: str, limit: int = 4000) -> str:
    return value if len(value) <= limit else value[-limit:]


def _usage(value: dict) -> dict:
    """Normalize Codex CLI token usage while retaining the original fields."""
    result = dict(value) if isinstance(value, dict) else {}
    aliases = {
        "input_tokens": ("input_tokens", "prompt_tokens"),
        "cached_input_tokens": ("cached_input_tokens", "cached_tokens"),
        "output_tokens": ("output_tokens", "completion_tokens"),
        "reasoning_tokens": ("reasoning_tokens", "reasoning_output_tokens"),
    }
    for target, keys in aliases.items():
        for key in keys:
            if key in result:
                result[target] = result[key]
                break
    return result


def _schema_error(text: str, schema: dict) -> str | None:
    """Fail closed for the small JSON Schema subset used by structured agent calls."""
    try:
        value = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return "Codex response did not satisfy requested output schema: expected JSON"
    if schema.get("type") == "object":
        if not isinstance(value, dict):
            return "Codex response did not satisfy requested output schema: expected an object"
        for key in schema.get("required", []):
            if key not in value:
                return f"Codex response did not satisfy requested output schema: missing {key!r}"
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(schema.get("properties", {}))
            if extra:
                return f"Codex response did not satisfy requested output schema: unexpected fields {sorted(extra)}"
        for key, rule in schema.get("properties", {}).items():
            if key in value and rule.get("type") == "string" and not isinstance(value[key], str):
                return f"Codex response did not satisfy requested output schema: {key!r} must be a string"
    return None
