from __future__ import annotations

import json
import urllib.error
import urllib.request

from .base import Completion, Message, ProviderError, register


@register("ollama")
class OllamaProvider:
    def __init__(self, model: str = "llama3.1", host: str = "http://localhost:11434", timeout: float = 300):
        self.model, self.host, self.timeout = model, host.rstrip("/"), timeout

    def available(self) -> bool:
        try:
            urllib.request.urlopen(f"{self.host}/api/tags", timeout=2).close()
            return True
        except (urllib.error.URLError, OSError):
            return False

    def complete(self, messages: list[Message]) -> Completion:
        body = json.dumps({
            "model": self.model,
            "stream": False,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }).encode()
        req = urllib.request.Request(f"{self.host}/api/chat", body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.load(r)
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
            raise ProviderError(str(e)) from e
        return Completion(text=data["message"]["content"], provider=self.name, model=self.model, raw=data)
