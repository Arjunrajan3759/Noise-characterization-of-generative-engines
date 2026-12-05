"""SQLite append/read API. The schema enforces append-only writes independently."""

import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

TABLES = ("experiments", "models", "runs", "attempts", "parsed", "canaries")


class Database(AbstractContextManager["Database"]):
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        existing = self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        if not existing:
            self.connection.executescript(
                Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            )

    def append_many(self, rows: Iterable[tuple[str, Mapping[str, Any]]]) -> None:
        with self.connection:
            for table, values in rows:
                if table not in TABLES:
                    raise ValueError("unknown table")
                allowed = {
                    row["name"] for row in self.connection.execute(f"PRAGMA table_info({table})")
                }
                if not values or not set(values) <= allowed:
                    raise ValueError("unknown or empty columns")
                columns = ",".join(values)
                placeholders = ",".join("?" for _ in values)
                self.connection.execute(
                    f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                    tuple(values.values()),
                )

    def append(self, table: str, values: Mapping[str, Any]) -> None:
        self.append_many([(table, values)])

    def read(self, table: str, **filters: Any) -> list[dict[str, Any]]:
        if table not in TABLES:
            raise ValueError("unknown table")
        allowed = {row["name"] for row in self.connection.execute(f"PRAGMA table_info({table})")}
        if not set(filters) <= allowed:
            raise ValueError("unknown filter")
        where = " AND ".join(f"{column}=?" for column in filters)
        sql = f"SELECT * FROM {table}" + (f" WHERE {where}" if where else "")
        return [dict(row) for row in self.connection.execute(sql, tuple(filters.values()))]

    def __exit__(self, *args: object) -> None:
        self.connection.close()
