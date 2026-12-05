"""Read an explicit config/parser snapshot and select latest infrastructure rounds."""

import json
from typing import Any

from harness.config import ExperimentConfig, config_hash
from harness.corpus import Corpus
from harness.storage.db import Database


def analysis_frame(
    db: Database, cfg: ExperimentConfig, corpus: Corpus, parser_version: str
) -> list[dict[str, Any]]:
    runs = db.read("runs", config_hash=config_hash(cfg))
    parsed = {row["run_key"]: row for row in db.read("parsed", parser_version=parser_version)}
    models = {model.id: model for model in cfg.models}
    queries = {query.id: query for query in corpus.queries}
    latest: dict[tuple[str, str, str, int], dict[str, Any]] = {}
    for run in runs:
        key = (run["model_id"], run["condition"], run["query_id"], run["run_idx"])
        if key not in latest or run["retry_round"] > latest[key]["retry_round"]:
            latest[key] = run
    frame = []
    for key in sorted(latest):
        run = latest[key]
        if run["run_key"] not in parsed:
            raise ValueError("unparsed runs exist; run harness parse first")
        model = models[run["model_id"]]
        value = parsed[run["run_key"]]
        frame.append(
            {
                **run,
                **value,
                "cited_doc_ids": json.loads(value["cited_json"] or "[]"),
                "query_class": queries[run["query_id"]].query_class,
                "arm": model.arm,
                "calibration": model.calibration,
                "synthetic": model.backend == "synthetic",
            }
        )
    if not frame:
        raise ValueError("no stored runs for this config")
    return frame
