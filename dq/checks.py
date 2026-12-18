"""The checks themselves. Each one takes rows and its config, and returns
a Result with the number it actually saw -- an alert that says "check
failed" without the number is an alert someone has to go and reproduce.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class Result:
    check: str
    status: str  # pass | warn | fail
    message: str
    observed: float | str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "pass"


def _parse_ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, tz=timezone.utc)
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def freshness(rows, cfg, now: datetime | None = None) -> Result:
    """How old is the newest row?

    This is the check that catches the pipeline that stopped running, which
    in my experience is more common than the pipeline that ran and produced
    nonsense. A table can pass every other check while being four days old.
    """
    column, max_lag = cfg["column"], cfg["max_lag_hours"]
    now = now or datetime.now(timezone.utc)
    stamps = [t for t in (_parse_ts(r.get(column)) for r in rows) if t]
    if not stamps:
        return Result("freshness", "fail", f"no readable timestamps in {column}")
    lag_hours = (now - max(stamps)).total_seconds() / 3600
    # Future timestamps are their own problem -- usually a timezone bug
    # upstream, and they make freshness look perfect forever.
    if lag_hours < -1:
        return Result("freshness", "warn", f"newest {column} is {-lag_hours:.1f}h in the future", round(lag_hours, 2))
    status = "pass" if lag_hours <= max_lag else "fail"
    return Result("freshness", status, f"newest row is {lag_hours:.1f}h old (limit {max_lag}h)", round(lag_hours, 2))


def volume(rows, cfg, history: list[int] | None = None) -> Result:
    """Row count against its own recent history, not against a fixed number.

    Fixed thresholds rot. A table that grows 20% a quarter will be tripping
    last year's limit every Monday, and then people mute the alert, and then
    the alert may as well not exist.
    """
    count = len(rows)
    if count == 0:
        return Result("volume", "fail", "no rows at all", 0)
    if not history or len(history) < 3:
        floor = cfg.get("min_rows", 1)
        status = "pass" if count >= floor else "fail"
        return Result("volume", status, f"{count} rows, not enough history yet to judge (floor {floor})", count)

    typical = statistics.median(history)
    deviation = abs(count - typical) / typical if typical else 0
    warn_at, fail_at = cfg.get("warn_deviation", 0.3), cfg.get("fail_deviation", 0.6)
    status = "fail" if deviation >= fail_at else "warn" if deviation >= warn_at else "pass"
    return Result(
        "volume",
        status,
        f"{count} rows against a recent median of {typical:.0f} ({deviation:.0%} off)",
        count,
    )


def null_rate(rows, cfg) -> Result:
    column, limit = cfg["column"], cfg.get("max_null_rate", 0.0)
    if not rows:
        return Result(f"null_rate:{column}", "fail", "no rows")
    nulls = sum(1 for r in rows if r.get(column) in (None, ""))
    rate = nulls / len(rows)
    status = "pass" if rate <= limit else "fail"
    return Result(f"null_rate:{column}", status, f"{nulls}/{len(rows)} null ({rate:.1%}, limit {limit:.1%})", round(rate, 4))


def uniqueness(rows, cfg) -> Result:
    keys = cfg["columns"]
    seen: dict[tuple, int] = {}
    for row in rows:
        key = tuple(row.get(k) for k in keys)
        seen[key] = seen.get(key, 0) + 1
    dupes = {k: n for k, n in seen.items() if n > 1}
    if not dupes:
        return Result(f"uniqueness:{'+'.join(keys)}", "pass", f"{len(seen)} distinct keys", len(seen))
    example = next(iter(dupes))
    return Result(
        f"uniqueness:{'+'.join(keys)}",
        "fail",
        f"{len(dupes)} duplicated keys, e.g. {example} appears {dupes[example]} times",
        len(dupes),
    )


def accepted_values(rows, cfg) -> Result:
    column, allowed = cfg["column"], set(cfg["values"])
    unexpected = sorted({str(r[column]) for r in rows if r.get(column) is not None and r[column] not in allowed})
    if not unexpected:
        return Result(f"accepted_values:{column}", "pass", "nothing unexpected")
    # Warn rather than fail by default. A new status value is usually a
    # product change nobody mentioned, not corruption, and failing the
    # pipeline over it punishes the wrong team.
    return Result(
        f"accepted_values:{column}",
        cfg.get("severity", "warn"),
        f"values not in the list: {', '.join(unexpected)}",
        ", ".join(unexpected),
    )


def referential(rows, cfg, reference_rows=None) -> Result:
    """Every customer_id in orders should exist in customers.

    Orphans are the check people skip because it needs a second dataset, and
    then a join in Gold silently drops 4% of revenue.
    """
    column, ref_column = cfg["column"], cfg.get("reference_column", cfg["column"])
    if reference_rows is None:
        return Result(f"referential:{column}", "warn", "reference dataset wasn't provided, check skipped")
    known = {r.get(ref_column) for r in reference_rows}
    orphans = sorted({str(r[column]) for r in rows if r.get(column) is not None and r[column] not in known})
    limit = cfg.get("max_orphans", 0)
    status = "pass" if len(orphans) <= limit else "fail"
    detail = f", e.g. {', '.join(orphans[:5])}" if orphans else ""
    return Result(f"referential:{column}", status, f"{len(orphans)} orphan keys{detail}", len(orphans))


REGISTRY = {
    "freshness": freshness,
    "volume": volume,
    "null_rate": null_rate,
    "uniqueness": uniqueness,
    "accepted_values": accepted_values,
    "referential": referential,
}
