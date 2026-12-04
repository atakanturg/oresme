"""Uses the user's own authenticated `claude` CLI via its documented non-interactive mode.
Oresme never reads or stores Claude credentials."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

from .base import Completion, Message, ProviderError, register


@register("claude-code")
class ClaudeCodeProvider:
    def __init__(self, binary: str = "claude", model: str | None = None, timeout: float = 300,
                 isolated: bool = False):
        """isolated=True runs a pure text completion: no tools, empty throwaway cwd, no saved session. The builder
        arm of blind comparisons uses it so it cannot read reference files or the web."""
        self.binary, self.model, self.timeout, self.isolated = binary, model, timeout, isolated

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def complete(self, messages: list[Message]) -> Completion:
        prompt = "\n\n".join(f"[{m.role}]\n{m.content}" for m in messages)
        cmd = [self.binary, "-p", "--output-format", "json"]
        if self.model:
            cmd += ["--model", self.model]
        if self.isolated:
            cmd += ["--tools", "", "--no-session-persistence"]
        try:
            with tempfile.TemporaryDirectory() as empty:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout,
                                      cwd=empty if self.isolated else None)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ProviderError(str(e)) from e
        if proc.returncode != 0:
            raise ProviderError(proc.stderr.strip() or f"exit {proc.returncode}")
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise ProviderError(f"unparseable output: {e}") from e
        return Completion(text=data.get("result", ""), provider=self.name, model=self.model, raw=data)
