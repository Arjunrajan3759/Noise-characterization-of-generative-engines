"""Scripted test backend and explicitly synthetic demo simulator."""

import json
import random
import re
from collections.abc import Mapping, Sequence

from harness.adapters.base import ChatRequest, ChatResponse, TransportError
from harness.config import Synthetic, digest


class ScriptedBackend:
    def __init__(
        self, script: Mapping[tuple[str, int], Sequence[ChatResponse | TransportError]]
    ) -> None:
        self.script = {key: list(values) for key, values in script.items()}
        self.calls: list[ChatRequest] = []

    def complete(self, req: ChatRequest) -> ChatResponse:
        self.calls.append(req)
        key = (str(req.extra["query_id"]), int(req.extra["run_idx"]))
        result = self.script[key].pop(0)
        if isinstance(result, TransportError):
            raise result
        return result


FakeBackend = ScriptedBackend


class SyntheticBackend:
    def __init__(self, parameters: Synthetic) -> None:
        self.parameters = parameters

    def complete(self, req: ChatRequest) -> ChatResponse:
        rng = random.Random(req.seed)
        documents = re.findall(r"\[DOC id=(D\d+) [^\n]+\]\n(.*?)(?=\n\n|$)", req.user, re.S)
        if not documents:
            raise TransportError("other", "synthetic prompt contains no documents")
        query = req.user.rsplit("\n\n", 1)[-1]
        index = int(digest(query)[:8], 16) % len(documents)
        if "head passphrase" in query.lower():
            index = 0
        elif "tail passphrase" in query.lower():
            index = len(documents) - 1
        elif req.temperature > 0 and rng.random() > self.parameters.stay_probability:
            index = rng.randrange(len(documents))
        doc_id, body = documents[index]
        cited = [doc_id]
        answer = ". ".join(body.split(". ")[:2])
        if rng.random() < self.parameters.invalid_doc_rate:
            cited.append("D99999")
        text = json.dumps({"answer": answer, "cited_doc_ids": cited})
        if rng.random() < self.parameters.format_fail_rate:
            text = "synthetic malformed output"
        tokens = max(1, round(self.parameters.mean_tokens * rng.uniform(0.8, 1.2)))
        return ChatResponse(
            text, None, "stop", len(req.user.split()), tokens, 0, tokens * 10, {"synthetic": True}
        )
