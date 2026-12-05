"""Deterministic retry jitter and complete per-attempt observations."""

import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from harness.adapters.base import ChatBackend, ChatRequest, ChatResponse, TransportError
from harness.config import Execution


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class RetryingBackend:
    def __init__(
        self,
        inner: ChatBackend,
        policy: Execution,
        sleep: Callable[[float], None] = time.sleep,
        observe: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.inner = inner
        self.policy = policy
        self.sleep = sleep
        self.observe = observe
        self.attempts: list[dict[str, Any]] = []

    def complete(self, req: ChatRequest) -> ChatResponse:
        self.attempts = []
        rng = random.Random(req.seed)
        for index in range(self.policy.max_retries + 1):
            attempt: dict[str, Any] = {"attempt_idx": index, "started_utc": utc_now()}
            try:
                response = self.inner.complete(req)
            except TransportError as exc:
                attempt.update(outcome=exc.kind, detail=exc.detail)
                self.record(attempt)
                if exc.kind == "other" or index == self.policy.max_retries:
                    raise
                delay = self.policy.backoff_base_s * 2**index
                self.sleep(delay * rng.uniform(1 - self.policy.jitter, 1 + self.policy.jitter))
            else:
                attempt.update(outcome="ok", detail=response.wire_text)
                self.record(attempt)
                return response
        raise RuntimeError("unreachable retry state")

    def record(self, attempt: dict[str, Any]) -> None:
        self.attempts.append(attempt)
        if self.observe:
            self.observe(attempt.copy())
