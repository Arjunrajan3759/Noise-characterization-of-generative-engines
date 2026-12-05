"""Single-request bucket, applied to every transport attempt."""

import time
from collections.abc import Callable

from harness.adapters.base import ChatBackend, ChatRequest, ChatResponse


class RateLimitedBackend:
    def __init__(
        self,
        inner: ChatBackend,
        rpm: float | None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.inner = inner
        self.interval = 60 / rpm if rpm else 0
        self.clock = clock
        self.sleep = sleep
        self.next_time = 0.0

    def complete(self, req: ChatRequest) -> ChatResponse:
        delay = self.next_time - self.clock()
        if delay > 0:
            self.sleep(delay)
        self.next_time = self.clock() + self.interval
        return self.inner.complete(req)
