import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

from harness.adapters.base import ChatRequest, ChatResponse, TransportError
from harness.adapters.fake import ScriptedBackend, SyntheticBackend
from harness.adapters.openai_compat import OpenAICompatBackend
from harness.adapters.ratelimit import RateLimitedBackend
from harness.adapters.retry import RetryingBackend
from harness.config import ExperimentConfig, Reasoning
from harness.corpus import load_corpus
from harness.prompt import build_prompt


def request() -> ChatRequest:
    return ChatRequest(
        "test",
        "system",
        "user",
        0.7,
        0.95,
        7,
        512,
        {"query_id": "Q01", "run_idx": 0, "top_k": 0, "min_p": 0, "repeat_penalty": 1},
    )


def response() -> ChatResponse:
    return ChatResponse('{"answer":"ok","cited_doc_ids":["D01"]}', None, "stop", 8, 4, 0, 1, {})


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


def test_retry_and_rate_limit(cfg: ExperimentConfig) -> None:
    clock = Clock()
    script = ScriptedBackend(
        {
            ("Q01", 0): [
                TransportError("http_429", "busy"),
                TransportError("timeout", "slow"),
                response(),
            ]
        }
    )
    limited = RateLimitedBackend(script, 30, clock.time, clock.sleep)
    observations: list[dict[str, Any]] = []
    retry = RetryingBackend(limited, cfg.execution.local, clock.sleep, observations.append)
    assert retry.complete(request()) == response()
    assert clock.sleeps == [2, 4]
    assert [a["outcome"] for a in observations] == ["http_429", "timeout", "ok"]
    limited.inner = ScriptedBackend({("Q01", 0): [response(), response()]})
    limited.complete(request())
    limited.complete(request())
    assert clock.sleeps[-2:] == [2, 2]


@pytest.mark.parametrize("kind,count", [("other", 1), ("conn_error", 3)])
def test_retry_budget(cfg: ExperimentConfig, kind: str, count: int) -> None:
    script = ScriptedBackend({("Q01", 0): [TransportError(kind, "error")] * 3})
    retry = RetryingBackend(script, cfg.execution.local, lambda _: None)
    with pytest.raises(TransportError):
        retry.complete(request())
    assert len(script.calls) == count
    assert len(retry.attempts) == count


@pytest.fixture
def server() -> Any:
    state: dict[str, Any] = {"status": 200, "content": "answer"}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            state["request"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["authorization"] = self.headers.get("Authorization")
            self.send_response(state["status"])
            self.end_headers()
            result = {
                "choices": [
                    {
                        "message": {"content": state["content"], "reasoning_content": "thought"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 10,
                    "completion_tokens_details": {"reasoning_tokens": 3},
                },
            }
            self.wfile.write(json.dumps(result).encode("utf-8"))

        def log_message(self, *args: Any) -> None:
            pass

    service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=service.serve_forever, daemon=True)
    thread.start()
    state["endpoint"] = f"http://127.0.0.1:{service.server_port}/v1"
    try:
        yield state
    finally:
        service.shutdown()
        thread.join()
        service.server_close()


def test_http_payload_reasoning_and_tokens(
    cfg: ExperimentConfig, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = cfg.models[0].model_copy(deep=True)
    model.endpoint = server["endpoint"]
    model.api_key_env = "HARNESS_TEST_KEY"
    model.reasoning = Reasoning(mode="separate_field")
    monkeypatch.setenv("HARNESS_TEST_KEY", "test-secret")
    model.request_overrides = {"temperature": 0.2, "vendor_option": False}
    backend = OpenAICompatBackend(model, 2)
    result = backend.complete(request())
    assert result.completion_tokens == 10 and result.reasoning_tokens == 3
    assert result.reasoning_text == "thought"
    body = server["request"]
    assert server["authorization"] == "Bearer test-secret"
    assert body["temperature"] == 0.2
    assert body["messages"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "user"},
    ]
    assert body["stream"] is False and body["top_k"] == 0
    assert "num_ctx" not in body and "query_id" not in body
    assert "test-secret" not in repr(result)
    model.send_extras = False
    model.reasoning = Reasoning(mode="delimiter", delimiters=["<think>", "</think>"])
    server["content"] = "<think>hidden</think>visible"
    result = backend.complete(request())
    assert (result.text, result.reasoning_text) == ("visible", "hidden")
    assert "top_k" not in server["request"]


@pytest.mark.parametrize(
    "status,kind", [(400, "other"), (401, "other"), (429, "http_429"), (503, "http_5xx")]
)
def test_http_errors(cfg: ExperimentConfig, server: Any, status: int, kind: str) -> None:
    model = cfg.models[0].model_copy(update={"endpoint": server["endpoint"]})
    server["status"] = status
    with pytest.raises(TransportError) as error:
        OpenAICompatBackend(model, 2).complete(request())
    assert error.value.kind == kind


@pytest.mark.parametrize(
    "exception,kind", [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "conn_error")]
)
def test_transport_errors(
    cfg: ExperimentConfig, monkeypatch: pytest.MonkeyPatch, exception: type[Exception], kind: str
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise exception("test-secret")

    model = cfg.models[0].model_copy(update={"api_key_env": "HARNESS_TEST_KEY"})
    monkeypatch.setenv("HARNESS_TEST_KEY", "test-secret")
    monkeypatch.setattr(httpx, "post", fail)
    with pytest.raises(TransportError) as error:
        OpenAICompatBackend(model, 1).complete(request())
    assert error.value.kind == kind
    assert "test-secret" not in str(error.value)


def test_synthetic(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)
    system, user, _, _ = build_prompt(corpus, corpus.queries[2])
    req = replace(request(), system=system, user=user)
    backend = SyntheticBackend(cfg.models[0].synthetic)
    assert backend.complete(req) == backend.complete(req)
    assert backend.complete(req).raw == {"synthetic": True}
    assert len({backend.complete(replace(req, seed=i)).text for i in range(200)}) > 1
    parameters = cfg.models[0].synthetic.model_copy(update={"format_fail_rate": 1})
    assert SyntheticBackend(parameters).complete(req).text == "synthetic malformed output"
