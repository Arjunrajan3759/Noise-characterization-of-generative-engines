"""Portable argparse entry point with concise failures."""

import argparse
import json
import logging
import os
import sqlite3
import sys
from pathlib import Path

from harness import commands
from harness.config import load_config
from harness.corpus import load_corpus
from harness.parse import PARSER_VERSION, parse_database
from harness.runner.executor import check_canaries
from harness.storage.db import Database


def find_repo_root(start: Path) -> Path:
    start = start.resolve()
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "harness").is_dir():
            return candidate
    raise ValueError(f"repository root not found from {start}")


def main(argv: list[str] | None = None) -> int:
    original_directory = Path.cwd()
    try:
        root = find_repo_root(original_directory)
    except ValueError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 1
    try:
        os.chdir(root)
        return run_cli(argv)
    finally:
        os.chdir(original_directory)


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in (
        "doctor",
        "plan",
        "run",
        "canary",
        "probe-noise",
        "quick",
        "parse",
        "analyze",
        "figures",
        "export",
    ):
        command = sub.add_parser(name)
        command.add_argument(
            "--config",
            type=Path,
            default=Path("configs/quick.yaml" if name == "quick" else "configs/experiment.yaml"),
        )
        command.add_argument("--model")
        command.add_argument("--condition", choices=("primary", "floor"))
        command.add_argument("--allow-dirty", action="store_true")
        command.add_argument("--no-retry-infra", action="store_true")
        command.add_argument("--strict", action="store_true")
        command.add_argument("--parser-version", default=PARSER_VERSION)
        command.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        cfg = load_config(args.config)
        if args.command == "export":
            from harness.export import export_jsonl

            if args.out is None:
                raise ValueError("export requires --out")
            with Database(cfg.paths.db) as db:
                count = export_jsonl(db, cfg, args.out, args.parser_version)
            print(f"export: {count} rows")
            return 0
        if args.command == "figures":
            from harness.figures import generate_figures

            paths = generate_figures(cfg)
            print(f"figures: {len(paths)} PNG files in {cfg.paths.figures}")
            return 0
        if args.command == "doctor":
            errors = commands.doctor(cfg, args.strict)
            for error in errors:
                print(error, file=sys.stderr)
            from harness.provenance import collect_provenance

            print(json.dumps(collect_provenance(True), sort_keys=True))
            print(f"doctor: {'not ready' if errors else 'ready'} ({len(errors)} errors)")
            return int(bool(errors))
        corpus = load_corpus(cfg.paths, args.strict)
        if args.command == "analyze":
            from harness.analysis import analyze

            with Database(cfg.paths.db) as db:
                analyze(db, cfg, corpus, args.parser_version)
            print(f"analyze: six exports in {cfg.paths.exports}")
        elif args.command == "parse":
            with Database(cfg.paths.db) as db:
                count = parse_database(db, {d.id for d in corpus.documents}, args.parser_version)
            print(f"parse: {count} new parsed rows")
        elif args.command == "plan":
            print(commands.plan(cfg, corpus))
        elif args.command == "canary":
            if args.model is None:
                raise ValueError("canary requires --model")
            with Database(cfg.paths.db) as db:
                commands.initialize(db, cfg, args.allow_dirty)
                outcomes = check_canaries(
                    args.model, commands.backends(cfg)[args.model], corpus, db, cfg
                )
            print(json.dumps(outcomes, sort_keys=True))
            return int(not outcomes["tail"])
        else:
            if args.command == "quick":
                count = json.loads(commands.plan(cfg, corpus))["job_count"]
                print(f"SYNTHETIC DATA: plan {count} jobs")
            result = commands.run(
                cfg,
                args.allow_dirty or args.command == "quick",
                args.model,
                args.condition,
                args.no_retry_infra,
            )
            if args.command == "probe-noise":
                with Database(cfg.paths.db) as db:
                    sets: dict[str, set[tuple[str, ...]]] = {}
                    from harness.config import config_hash

                    for row in db.read("runs", config_hash=config_hash(cfg)):
                        if row["condition"] != "primary" or row["raw_response"] is None:
                            continue
                        try:
                            cited = tuple(
                                sorted(set(json.loads(row["raw_response"])["cited_doc_ids"]))
                            )
                        except (ValueError, KeyError, TypeError):
                            continue
                        label = row["model_id"] + "/" + row["query_id"]
                        sets.setdefault(label, set()).add(cited)
                print(json.dumps({key: len(value) for key, value in sets.items()}, sort_keys=True))
            if args.command == "quick" and not (
                result["stopped"] or result["aborted_models"] or result["infra_fail"]
            ):
                from harness.analysis import analyze
                from harness.figures import generate_figures

                with Database(cfg.paths.db) as db:
                    count = parse_database(db, {d.id for d in corpus.documents})
                    analyze(db, cfg, corpus)
                paths = generate_figures(cfg)
                print(f"SYNTHETIC DATA: {count} new parsed rows; six exports; {len(paths)} figures")
            print(json.dumps(result, sort_keys=True))
            return (
                130
                if result["stopped"]
                else int(bool(result["aborted_models"] or result["infra_fail"]))
            )
        return 0
    except (ValueError, OSError, sqlite3.Error, KeyError) as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
