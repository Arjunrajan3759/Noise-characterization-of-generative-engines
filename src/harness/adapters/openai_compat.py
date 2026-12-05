"""OpenAI-compatible transport; vendor switches live exclusively in config."""

import os
import time
from typing import Any

import httpx

from harness.adapters.base import ChatRequest, ChatResponse, TransportError
from harness.config import Model


def redact(text: str, secret: str | None) -> str:
    return text.replace(secret, "[REDACTED]") if secret else text


class OpenAICompatBackend:
    def __init__(self, model: Model, timeout_s: float) -> None:
        self.model = model
        self.timeout_s = timeout_s

    def complete(self, req: ChatRequest) -> ChatResponse:
        secret = os.environ.get(self.model.api_key_env) if self.model.api_key_env else None
        if self.model.api_key_env and not secret:
            raise TransportError("other", f"missing environment variable {self.model.api_key_env}")
        headers = {"Authorization": f"Bearer {secret}"} if secret else {}
        body: dict[str, Any] = {
            "model": self.model.served_name,
            "messages": [
                {"role": "system", "content": req.system},
                {"role": "user", "content": req.user},
            ],
            "temperature": req.temperature,
            "top_p": req.top_p,
            "seed": req.seed,
            "max_tokens": req.max_tokens,
            "stream": False,
        }
        if self.model.send_extras:
            body.update(
                {
                    key: req.extra[key]
                    for key in ("top_k", "min_p", "repeat_penalty")
                    if key in req.extra
                }
            )
        body.update(self.model.request_overrides)
        started = time.perf_counter()
        try:
            response = httpx.post(
                self.model.endpoint.rstrip("/") + "/chat/completions",
                json=body,
                headers=headers,
                timeout=self.timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise TransportError("timeout", redact(str(exc), secret)) from None
        except httpx.RequestError as exc:
            raise TransportError("conn_error", redact(str(exc), secret)) from None
        if response.status_code >= 400:
            status = response.status_code
            kind = "http_429" if status == 429 else "http_5xx" if status >= 500 else "other"
            raise TransportError(kind, redact(f"HTTP {status}: {response.text}", secret))
        if secret and secret in response.text:
            raise TransportError("other", "provider echoed a credential; response not stored")
        try:
            raw = response.json()
            message = raw["choices"][0]["message"]
            text = message.get("content") or ""
            if not isinstance(text, str):
                raise ValueError("content must be text")
            reasoning = None
            mode = self.model.reasoning.mode
            if mode == "separate_field":
                reasoning = message.get("reasoning_content") or message.get("reasoning")
            elif mode == "delimiter":
                opening, closing = self.model.reasoning.delimiters
                start = text.find(opening)
                end = text.find(closing, start + len(opening)) if start >= 0 else -1
                if start >= 0 and end >= 0:
                    reasoning = text[start + len(opening) : end]
                    text = text[:start] + text[end + len(closing) :]
            usage = raw.get("usage") or {}
            details = usage.get("completion_tokens_details") or {}
            return ChatResponse(
                text,
                reasoning,
                raw["choices"][0].get("finish_reason"),
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
                details.get("reasoning_tokens"),
                int((time.perf_counter() - started) * 1000),
                raw,
                response.text,
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise TransportError(
                "other", redact(f"invalid provider response: {exc}", secret)
            ) from None
