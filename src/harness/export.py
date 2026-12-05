"""Lossless stored-row JSONL export, scoped to an explicit experiment."""

from pathlib import Path

from harness.config import ExperimentConfig, canonical_json, config_hash
from harness.storage.db import Database


def export_jsonl(db: Database, cfg: ExperimentConfig, out: Path, parser_version: str) -> int:
    out.mkdir(parents=True, exist_ok=True)
    runs = db.read("runs", config_hash=config_hash(cfg))
    keys = {run["run_key"] for run in runs}
    model_ids = {run["model_id"] for run in runs}
    tables = {
        "experiments": db.read("experiments", config_hash=config_hash(cfg)),
        "models": [row for row in db.read("models") if row["model_id"] in model_ids],
        "runs": runs,
        "attempts": [row for row in db.read("attempts") if row["run_key"] in keys],
        "parsed": [
            row
            for row in db.read("parsed", parser_version=parser_version)
            if row["run_key"] in keys
        ],
        "canaries": db.read("canaries", config_hash=config_hash(cfg)),
    }
    for name, rows in tables.items():
        with (out / f"{name}.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            for row in sorted(rows, key=canonical_json):
                watermark = (
                    "SYNTHETIC DATA" if all(m.backend == "synthetic" for m in cfg.models) else ""
                )
                file.write(canonical_json({**row, "watermark": watermark}) + "\n")
    return sum(len(rows) for rows in tables.values())
