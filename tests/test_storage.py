import sqlite3
from pathlib import Path
from typing import Any

import pytest

from harness.storage.db import TABLES, Database


def populate(db: Database) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {
        "experiments": {
            "config_hash": "c",
            "spec_version": "v",
            "git_commit": "g",
            "config_json": "{}",
            "created_utc": "now",
        },
        "models": {"model_id": "m", "arm": "local"},
        "runs": {
            "run_key": "r",
            "config_hash": "c",
            "model_id": "m",
            "condition": "primary",
            "query_id": "Q01",
            "run_idx": 0,
            "seed": 1,
            "template_hash": "t",
            "prompt_hash": "p",
            "transport_status": "completed",
            "attempts": 1,
            "started_utc": "now",
            "ended_utc": "now",
        },
        "attempts": {"run_key": "r", "attempt_idx": 0, "outcome": "ok", "started_utc": "now"},
        "parsed": {"run_key": "r", "parser_version": "1", "status": "ok", "created_utc": "now"},
        "canaries": {
            "model_id": "m",
            "config_hash": "c",
            "canary_kind": "head",
            "passed": 1,
            "created_utc": "now",
        },
    }
    db.append_many(rows.items())
    return rows


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_triggers(tmp_path: Path, table: str, operation: str) -> None:
    with Database(tmp_path / "test.sqlite") as db:
        populate(db)
        column = next(iter(db.read(table)[0]))
        sql = (
            f"UPDATE {table} SET {column}={column}"
            if operation == "UPDATE"
            else f"DELETE FROM {table}"
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.connection.execute(sql)
        assert len(db.read(table)) == 1


def test_duplicate_and_resume_storage(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite"
    with Database(path) as db:
        rows = populate(db)
        assert db.connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        with pytest.raises(sqlite3.IntegrityError):
            db.append("runs", rows["runs"])
    with Database(path) as db:
        assert db.read("runs", run_key="r")[0]["retry_round"] == 0
        with pytest.raises(ValueError):
            db.read("runs", unknown="x")
