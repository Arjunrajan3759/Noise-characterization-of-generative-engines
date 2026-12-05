"""The single backend interface."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

ErrorKind = Literal["timeout", "http_429", "http_5xx", "conn_error", "other"]


class TransportError(Exception):
    def __init__(self, kind: ErrorKind, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True)
class ChatRequest:
    model: str
    system: str
    user: str
    temperature: float
    top_p: float
    seed: int
    max_tokens: int
    extra: Mapping[str, Any]


@dataclass(frozen=True)
class ChatResponse:
    text: str
    reasoning_text: str | None
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    reasoning_tokens: int | None
    latency_ms: int
    raw: Mapping[str, Any]
    wire_text: str | None = None


class ChatBackend(Protocol):
    def complete(self, req: ChatRequest) -> ChatResponse: ...
