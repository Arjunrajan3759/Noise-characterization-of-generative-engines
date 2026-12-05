"""Portable argparse entry point with concise failures."""

import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

from harness import commands
from harness.config import load_config
from harness.corpus import load_corpus
from harness.parse import PARSER_VERSION, parse_database
from harness.runner.executor import check_canaries
from harness.storage.db import Database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "plan", "run", "canary", "probe-noise", "quick", "parse"):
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
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        cfg = load_config(args.config)
        if args.command == "doctor":
            errors = commands.doctor(cfg, args.strict)
            for error in errors:
                print(error, file=sys.stderr)
            print(f"doctor: {'not ready' if errors else 'ready'} ({len(errors)} errors)")
            return int(bool(errors))
        corpus = load_corpus(cfg.paths, args.strict)
        if args.command == "parse":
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
                    for row in db.read("runs"):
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
