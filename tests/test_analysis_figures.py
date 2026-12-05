import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from matplotlib.figure import Figure

from harness import commands
from harness.analysis import aggregate, analyze
from harness.analysis_frames import analysis_frame
from harness.cli import main
from harness.config import ExperimentConfig, load_config
from harness.corpus import load_corpus
from harness.export import export_jsonl
from harness.figures import generate_figures, validate_models
from harness.parse import parse_database
from harness.runner.executor import execute
from harness.runner.planner import plan_jobs
from harness.storage.db import Database


@pytest.fixture
def artifacts(tmp_path: Path) -> ExperimentConfig:
    cfg = load_config("configs/quick.yaml")
    cfg.bootstrap_B = 30
    cfg.paths.db = tmp_path / "runs.sqlite"
    cfg.paths.exports = tmp_path / "exports"
    cfg.paths.figures = tmp_path / "figures"
    corpus = load_corpus(cfg.paths)
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        execute(plan_jobs(cfg, corpus, corpus.queries), commands.backends(cfg), db, cfg, corpus)
        parse_database(db, {doc.id for doc in corpus.documents})
        analyze(db, cfg, corpus)
    return cfg


def test_exports_and_determinism(artifacts: ExperimentConfig) -> None:
    cfg = artifacts
    expected = {
        "model_summary.csv",
        "per_query.csv",
        "paired_differences.csv",
        "noise_floor.csv",
        "status_counts.csv",
        "meta.json",
    }
    assert {path.name for path in cfg.paths.exports.iterdir()} == expected
    before = {path.name: path.read_bytes() for path in cfg.paths.exports.iterdir()}
    with Database(cfg.paths.db) as db:
        frame = analysis_frame(db, cfg, load_corpus(cfg.paths), "1")
        assert len(frame) == 126
        analyze(db, cfg, load_corpus(cfg.paths))
        assert export_jsonl(db, cfg, cfg.paths.exports / "raw", "1") > 126
    assert before == {name: (cfg.paths.exports / name).read_bytes() for name in expected}
    summary = pd.read_csv(cfg.paths.exports / "model_summary.csv", encoding="utf-8")
    assert not summary.incomplete.any()
    for metric in ("C", "A", "G", "C_U", "C_D", "C_C", "availability"):
        assert summary[[metric, metric + "_low", metric + "_high"]].notna().all().all()
    assert set(summary.watermark) == {"SYNTHETIC DATA"}
    pairs = pd.read_csv(cfg.paths.exports / "paired_differences.csv", encoding="utf-8")
    assert not pairs.model_a.str.contains("calibration").any()
    assert not pairs.model_b.str.contains("calibration").any()
    counts = pd.read_csv(cfg.paths.exports / "status_counts.csv", encoding="utf-8")
    assert counts["count"].sum() == 126
    meta = json.loads((cfg.paths.exports / "meta.json").read_text(encoding="utf-8"))
    assert len(meta["data_hash"]) == 64 and meta["parser_version"] == "1"
    assert meta["embedding_status"] == "skipped"
    for path in (cfg.paths.exports / "raw").glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            assert json.loads(line)["watermark"] == "SYNTHETIC DATA"


def test_figures_watermark(artifacts: ExperimentConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    texts: list[str] = []
    original = Figure.savefig

    def save(figure: Figure, *args: Any, **kwargs: Any) -> Any:
        texts.extend(text.get_text() for text in figure.texts)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", save)
    paths = generate_figures(artifacts)
    assert len(paths) == 4
    assert texts.count("SYNTHETIC DATA") == 4
    assert sum("SHA-256" in text and "rc2" in text for text in texts) == 4
    for path in paths:
        assert path.read_bytes().startswith(b"\x89PNG")
        assert b"SYNTHETIC DATA" in path.read_bytes()


def test_no_mixing(artifacts: ExperimentConfig) -> None:
    path = artifacts.paths.exports / "model_summary.csv"
    frame = pd.read_csv(path, encoding="utf-8")
    frame.loc[0, "model_id"] = "local/real"
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
    with pytest.raises(ValueError, match="mix"):
        generate_figures(artifacts)
    assert validate_models(pd.DataFrame({"model_id": ["local/a", "hosted/b"]})) is False


def test_doctor_and_plan(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(commands, "runtime_metadata", lambda *args: {"metadata_unavailable": True})
    assert main(["doctor", "--config", "configs/experiment.yaml"]) == 1
    captured = capsys.readouterr()
    assert "empty corpus" in captured.err and "null file_sha256" in captured.err
    assert "unreachable" in captured.err and "Traceback" not in captured.err
    assert main(["plan", "--config", "configs/quick.yaml"]) == 0
    first = capsys.readouterr().out.encode("utf-8")
    assert main(["plan", "--config", "configs/quick.yaml"]) == 0
    assert first == capsys.readouterr().out.encode("utf-8")


def test_unequal_telemetry_weighting(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)

    def run(query: str, tokens: int) -> dict[str, Any]:
        return {
            "query_id": query,
            "query_class": "U",
            "status": "ok",
            "cited_doc_ids": ["D01"],
            "answer": "amber-kite",
            "completion_tokens": tokens,
            "latency_ms": 1000,
        }

    first = [run("Q01", 10)]
    second = [run("Q02", 20), run("Q02", 20), run("Q02", 20)]
    assert aggregate([first, second], corpus)["G"] == 17.5


def test_seed_collision_guard(cfg: ExperimentConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    corpus = load_corpus(cfg.paths)
    monkeypatch.setattr("harness.runner.planner.derive_seed", lambda *args: 1)
    with pytest.raises(ValueError, match="collision"):
        plan_jobs(cfg, corpus, corpus.queries)
