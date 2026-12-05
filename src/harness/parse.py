"""Versioned deterministic output parsing; no model calls or repair heuristics."""

import json
from dataclasses import asdict, dataclass
from typing import Any

from harness.adapters.retry import utc_now
from harness.storage.db import Database

PARSER_VERSION = "1"


@dataclass(frozen=True)
class ParsedRun:
    status: str
    parse_level: int | None = None
    answer: str | None = None
    cited_doc_ids: list[str] | None = None


def canonical_doc_id(value: str) -> str:
    return value.strip().upper()


def first_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    quoted = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def parse_output(text: str, corpus_ids: set[str]) -> ParsedRun:
    level = 1
    try:
        obj = json.loads(text.strip())
    except (ValueError, TypeError):
        span = first_object(text)
        if span is None:
            return ParsedRun("format_fail")
        try:
            obj = json.loads(span)
        except ValueError:
            return ParsedRun("format_fail")
        level = 2
    if not isinstance(obj, dict) or not isinstance(obj.get("answer"), str):
        return ParsedRun("format_fail")
    cited = obj.get("cited_doc_ids")
    if not isinstance(cited, list) or not all(isinstance(item, str) for item in cited):
        return ParsedRun("format_fail")
    cited = [canonical_doc_id(item) for item in cited]
    status = "ok" if set(cited) <= corpus_ids else "invalid_doc_id"
    return ParsedRun(status, level, obj["answer"], cited)


def parse_database(db: Database, corpus_ids: set[str], parser_version: str = PARSER_VERSION) -> int:
    if parser_version != PARSER_VERSION:
        raise ValueError(f"unsupported parser version: {parser_version}")
    existing = {row["run_key"] for row in db.read("parsed", parser_version=parser_version)}
    count = 0
    for run in db.read("runs"):
        if run["run_key"] in existing:
            continue
        parsed = (
            ParsedRun("infra_fail")
            if run["transport_status"] == "infra_fail"
            else parse_output(run["raw_response"] or "", corpus_ids)
        )
        values: dict[str, Any] = asdict(parsed)
        cited = values.pop("cited_doc_ids")
        values.update(
            run_key=run["run_key"],
            parser_version=parser_version,
            cited_json=json.dumps(cited) if cited is not None else None,
            truncated=int(run["finish_reason"] == "length"),
            created_utc=utc_now(),
        )
        db.append("parsed", values)
        count += 1
    return count
