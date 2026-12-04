from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass
class Completion:
    text: str
    provider: str
    model: str | None = None
    raw: dict = field(default_factory=dict)


class ProviderError(RuntimeError):
    pass


class Provider(Protocol):
    name: str

    def available(self) -> bool: ...

    def complete(self, messages: list[Message]) -> Completion: ...


_REGISTRY: dict[str, type] = {}


def register(name: str):
    def deco(cls):
        cls.name = name
        _REGISTRY[name] = cls
        return cls

    return deco


def get_provider(name: str, **kwargs) -> Provider:
    try:
        return _REGISTRY[name](**kwargs)
    except KeyError:
        raise ProviderError(f"unknown provider {name!r}; known: {sorted(_REGISTRY)}") from None


def provider_names() -> list[str]:
    return sorted(_REGISTRY)
