"""Normative corpus, query, gold, and canary formats."""

import re
import warnings
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field

from harness.config import Paths, Schema, read_text


class Document(Schema):
    id: str = Field(pattern=r"^D\d{2,}$")
    title: str = Field(min_length=1)
    effective_date: date
    status: Literal["current", "superseded", "draft"]
    body: str = Field(min_length=1)


class Query(Schema):
    id: str = Field(pattern=r"^Q\d{2,}$")
    query_class: Literal["U", "D", "C"] = Field(alias="class")
    text: str = Field(min_length=1)


class Gold(Schema):
    id: str
    gold_doc_ids: list[str] = Field(min_length=1)
    must_match: list[str]
    must_not_match: list[str]


class Canary(Schema):
    kind: Literal["head", "tail"]
    doc_id: str
    text: str = Field(min_length=1)
    must_match: list[str] = Field(min_length=1)


@dataclass(frozen=True)
class Corpus:
    documents: list[Document]
    queries: list[Query]
    gold: dict[str, Gold]
    canaries: list[Canary]
    system: str


def normalized(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.split("\n"))


def load_documents(path: Path) -> list[Document]:
    documents = []
    for source in sorted(path.glob("*.md")):
        text = normalized(read_text(source))
        parts = text.split("---\n", 2)
        if len(parts) != 3 or parts[0]:
            raise ValueError(f"invalid front matter: {source}")
        metadata = yaml.safe_load(parts[1])
        document = Document.model_validate({**metadata, "body": parts[2].strip()})
        if source.stem != document.id:
            raise ValueError(f"filename and document ID disagree: {source}")
        documents.append(document)
    if not documents:
        raise ValueError(f"empty corpus: {path}")
    unique([d.id for d in documents], "document")
    return sorted(documents, key=lambda doc: doc.id)


def unique(ids: list[str], label: str) -> None:
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate {label} IDs")


def load_corpus(paths: Paths, strict: bool = False) -> Corpus:
    documents = load_documents(paths.corpus)
    system = read_text(paths.system_instruction)
    example_ids = [
        doc.id for doc in documents if re.search(rf"\b{re.escape(doc.id)}\b", system, re.IGNORECASE)
    ]
    if example_ids:
        raise ValueError(
            "system instruction contains corpus document IDs as whole tokens: "
            + ", ".join(example_ids)
        )
    queries = [Query.model_validate(row) for row in yaml.safe_load(read_text(paths.queries))]
    gold_list = [Gold.model_validate(row) for row in yaml.safe_load(read_text(paths.gold))]
    canaries = [Canary.model_validate(row) for row in yaml.safe_load(read_text(paths.canaries))]
    unique([q.id for q in queries], "query")
    unique([g.id for g in gold_list], "gold")
    unique([c.kind for c in canaries], "canary")
    gold = {g.id: g for g in gold_list}
    if not queries or set(gold) != {q.id for q in queries}:
        raise ValueError("missing gold or gold without a query")
    ids = {doc.id for doc in documents}
    for g in gold_list:
        if not set(g.gold_doc_ids) <= ids:
            raise ValueError("gold cites unknown document IDs")
        for pattern in g.must_match + g.must_not_match:
            re.compile(pattern, re.IGNORECASE)
    if {c.kind for c in canaries} != {"head", "tail"}:
        raise ValueError("head and tail canaries required")
    for canary in canaries:
        target = documents[0] if canary.kind == "head" else documents[-1]
        if canary.doc_id != target.id:
            raise ValueError("canary must target first/last document")
        for pattern in canary.must_match:
            matches = {d.id for d in documents if re.search(pattern, d.body, re.IGNORECASE)}
            if matches != {target.id}:
                raise ValueError("canary fact must match only its target document")
    word_counts = [len(doc.body.split()) for doc in documents]
    problems = []
    if any(not 120 <= count <= 250 for count in word_counts):
        problems.append("per-document word count outside 120..250")
    if sum(word_counts) > 5500:
        problems.append("corpus exceeds 5500 words")
    if problems:
        message = "; ".join(problems)
        if strict:
            raise ValueError(message)
        warnings.warn(message, UserWarning, stacklevel=2)
    return Corpus(
        documents,
        sorted(queries, key=lambda q: q.id),
        gold,
        canaries,
        system,
    )
