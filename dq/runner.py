"""Run a dataset's checks, print a report, exit non-zero if something failed.

    python -m dq.runner --config checks/orders.json --data sample_data/orders.jsonl

Exit codes: 0 clean, 1 warnings only, 2 a check failed. Airflow and
Databricks Jobs both care about the exit code and not much else, so the
distinction between warn and fail has to live there.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .alerts import send_alert
from .checks import REGISTRY, Result


def load_rows(path: str | Path) -> list[dict]:
    path = Path(path)
    if path.suffix == ".csv":
        with path.open(newline="") as handle:
            return list(csv.DictReader(handle))
    if path.suffix == ".json":
        return json.loads(path.read_text())
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run_checks(config: dict, rows: list[dict], references: dict | None = None, now=None) -> list[Result]:
    references = references or {}
    results = []
    for cfg in config["checks"]:
        kind = cfg["type"]
        if kind not in REGISTRY:
            # A typo in a config shouldn't look like a passing check.
            results.append(Result(kind, "fail", f"unknown check type {kind!r}"))
            continue
        if kind == "freshness":
            results.append(REGISTRY[kind](rows, cfg, now=now))
        elif kind == "volume":
            results.append(REGISTRY[kind](rows, cfg, history=cfg.get("history") or config.get("row_count_history")))
        elif kind == "referential":
            results.append(REGISTRY[kind](rows, cfg, reference_rows=references.get(cfg.get("reference"))))
        else:
            results.append(REGISTRY[kind](rows, cfg))
    return results


def report(dataset: str, results: list[Result]) -> dict:
    return {
        "dataset": dataset,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "fail" if any(r.status == "fail" for r in results)
        else "warn" if any(r.status == "warn" for r in results) else "pass",
        "results": [r.__dict__ for r in results],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--reference", action="append", default=[],
                        help="name=path, repeatable, for referential checks")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    parser.add_argument("--alert", action="store_true", help="post failures to DQ_WEBHOOK_URL")
    args = parser.parse_args(argv)

    config = json.loads(Path(args.config).read_text())
    rows = load_rows(args.data)
    references = {}
    for item in args.reference:
        name, _, path = item.partition("=")
        references[name] = load_rows(path)

    results = run_checks(config, rows, references)
    summary = report(config.get("dataset", "dataset"), results)

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"{summary['dataset']}: {len(rows)} rows, {summary['status'].upper()}")
        for r in results:
            print(f"  [{r.status:4}] {r.check} — {r.message}")

    if args.alert and summary["status"] != "pass":
        send_alert(summary)

    return {"pass": 0, "warn": 1, "fail": 2}[summary["status"]]


if __name__ == "__main__":
    sys.exit(main())
