import re
from pathlib import Path

import pytest
import yaml

from harness.config import ExperimentConfig, digest
from harness.corpus import load_corpus, unique
from harness.prompt import build_prompt


def test_prompt_order_and_hash(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths, strict=True)
    first = build_prompt(corpus, corpus.queries[0])
    corpus.documents.reverse()
    assert first == build_prompt(corpus, corpus.queries[0])
    system, user, template_hash, prompt_hash = first
    assert template_hash == digest(system)
    assert prompt_hash == digest(system + user)
    assert user.endswith(corpus.queries[0].text)
    assert user.index("id=D01") < user.index("id=D08")
    assert len(corpus.documents) == 8
    assert {q.query_class for q in corpus.queries} == {"U", "D", "C"}


def test_duplicate() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        unique(["Q01", "Q01"], "query")


@pytest.mark.parametrize("case", ["missing_gold", "invalid_gold", "class", "canary", "regex"])
def test_validation(cfg: ExperimentConfig, tmp_path: Path, case: str) -> None:
    paths = cfg.paths.model_copy(deep=True)
    field = "queries" if case == "class" else "canaries" if case == "canary" else "gold"
    data = yaml.safe_load(getattr(paths, field).read_text(encoding="utf-8"))
    if case == "missing_gold":
        data.pop()
    elif case == "invalid_gold":
        data[0]["gold_doc_ids"] = ["D99"]
    elif case == "class":
        data[0]["class"] = "Z"
    elif case == "canary":
        data[0]["doc_id"] = "D02"
    else:
        data[0]["must_match"] = ["["]
    target = tmp_path / "invalid.yaml"
    target.write_text(yaml.safe_dump(data), encoding="utf-8")
    setattr(paths, field, target)
    with pytest.raises((ValueError, re.error)):
        load_corpus(paths)


def test_newlines_and_word_budget(cfg: ExperimentConfig, tmp_path: Path) -> None:
    import shutil

    paths = cfg.paths.model_copy(deep=True)
    shutil.copytree(paths.corpus, tmp_path / "corpus")
    paths.corpus = tmp_path / "corpus"
    original = load_corpus(paths)
    for path in paths.corpus.glob("*.md"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert build_prompt(original, original.queries[0]) == build_prompt(
        load_corpus(paths), original.queries[0]
    )
    path = paths.corpus / "D06.md"
    text = path.read_text(encoding="utf-8").split("---", 2)
    path.write_text("---" + text[1] + "---\nShort body.\n", encoding="utf-8")
    with pytest.warns(UserWarning, match="word count"):
        load_corpus(paths)
    with pytest.raises(ValueError, match="word count"):
        load_corpus(paths, strict=True)
