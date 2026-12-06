import re
from pathlib import Path

import pytest
import yaml

from harness.cli import main
from harness.config import ExperimentConfig, digest
from harness.corpus import load_corpus, unique
from harness.prompt import build_prompt

SYSTEM_INSTRUCTION = (
    "You answer questions using only the documents provided below. Each document has an ID "
    "that starts with D followed by two digits. Documents may overlap or disagree.\n"
    "Rules:\n"
    "1. Use only information found in the documents. Do not use outside knowledge.\n"
    "2. Cite the IDs of the documents that support your answer, "
    "and only the ones you actually used.\n"
    "3. If the answer is not in the documents, say so in the answer and cite nothing.\n"
    "4. Respond with a single JSON object and nothing else. Every ID must be a quoted string. "
    "Use exactly this form, replacing the placeholders:\n"
    '{"answer": "<your answer>", "cited_doc_ids": ["<id>", "<id>"]}\n'
    "List at most 5 IDs, most important first.\n"
)


def test_exact_system_instruction(cfg: ExperimentConfig) -> None:
    assert cfg.paths.system_instruction.read_bytes() == SYSTEM_INSTRUCTION.encode("utf-8")
    corpus = load_corpus(cfg.paths)
    system, _, template_hash, _ = build_prompt(corpus, corpus.queries[0])
    assert system == SYSTEM_INSTRUCTION
    assert template_hash == digest(SYSTEM_INSTRUCTION)


@pytest.mark.parametrize("text", ["Cite <id>.", "XD01 D010 D01_suffix D99"])
def test_instruction_without_corpus_tokens(
    cfg: ExperimentConfig, tmp_path: Path, text: str
) -> None:
    instruction = tmp_path / "instruction.txt"
    instruction.write_text(text + "\n", encoding="utf-8")
    cfg.paths.system_instruction = instruction
    assert load_corpus(cfg.paths).system == text + "\n"


@pytest.mark.parametrize("text", ['Cite "D01".', "(D08)", "d01", "D01-copy"])
def test_instruction_corpus_tokens_fail(cfg: ExperimentConfig, tmp_path: Path, text: str) -> None:
    instruction = tmp_path / "instruction.txt"
    instruction.write_text(text + "\n", encoding="utf-8")
    cfg.paths.system_instruction = instruction
    with pytest.raises(ValueError, match="system instruction contains corpus document IDs"):
        load_corpus(cfg.paths)


def test_doctor_reports_instruction_id(
    cfg: ExperimentConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    instruction = tmp_path / "instruction.txt"
    instruction.write_text('Example: ["D01"]\n', encoding="utf-8")
    cfg.paths.system_instruction = instruction
    monkeypatch.setattr("harness.cli.load_config", lambda _: cfg)
    assert main(["doctor"]) == 1
    output = capsys.readouterr()
    assert "system instruction contains corpus document IDs as whole tokens: D01" in output.err
    assert "doctor: not ready (1 errors)" in output.out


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
