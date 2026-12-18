# The data quality checks I keep rewriting

Every platform I've worked on eventually needs the same six checks, and every time I found myself writing them again inside whatever orchestrator that team happened to use. This is my own version, pulled out on its own. No client code, no framework, standard library only.

It isn't trying to be Great Expectations or Soda. If a team already runs one of those, use it. This is for the much more common situation where the choice is between something small this week and nothing at all this quarter.

## The checks, in the order I actually care about them

1. **Freshness.** A table can pass every other check while being four days old. Pipelines that stop running cause more damage than pipelines that run badly, because nothing looks broken. Future timestamps warn too — that's usually a timezone bug, and it makes freshness look perfect forever.
2. **Volume, against its own history.** Fixed thresholds rot. A table growing 20% a quarter trips last year's limit every Monday, people mute the alert, and then the alert may as well not exist. This one compares against the recent median.
3. **Referential.** The check people skip because it needs a second dataset. Then a join in Gold quietly drops a few percent of revenue and nobody can say when it started.
4. **Uniqueness, null rate, accepted values.** The basics. A new status value warns rather than fails, because that's usually a product change nobody mentioned, and failing the pipeline punishes the wrong team.

Two rules run through all of it. Every result carries the number it saw, since an alert that only says "check failed" is an alert someone has to go and reproduce. And an unknown check type in a config fails loudly instead of being skipped, because a typo shouldn't look like a passing check.

## Running it

```bash
python -m dq.runner --config checks/orders.json \
    --data sample_data/orders.jsonl \
    --reference customers=sample_data/customers.jsonl
```

```
silver.orders: 6 rows, FAIL
  [fail] volume — 6 rows against a recent median of 1205 (100% off)
  [fail] null_rate:customer_id — 1/6 null (16.7%, limit 0.0%)
  [fail] uniqueness:order_id — 1 duplicated keys, e.g. ('o-2',) appears 2 times
  [warn] accepted_values:status — values not in the list: on_hold
  [fail] referential:customer_id — 1 orphan keys, e.g. c-99
```

The sample is six rows with something wrong in nearly every one, and it's dated, so freshness and volume fail too. That's the runner being right, not a bug in the demo.

Exit codes are 0 clean, 1 warnings, 2 failure. Airflow and Databricks Jobs care about the exit code and not much else, so that's where the warn/fail distinction has to live. `--json` gives a report you can land in a Delta table and trend, which is worth doing — "when did the null rate start climbing" is a question you'll get asked. `--alert` posts one message per run to `DQ_WEBHOOK_URL`, failures and warnings together. Six pings for one broken load is how a channel gets muted.

```bash
python -m unittest discover -s tests
```

## Where this stops being enough

It reads rows into memory. That's fine for the aggregate questions these checks ask if you push the counting into SQL first, and it stops being fine somewhere around the point where you're checking hundreds of millions of rows directly. At that size I'd keep the config format and the exit codes, and swap the implementations for Spark or warehouse queries returning the same `Result`.

The row count history also lives in the config here, which is honest for a demo and wrong for production. It should come from the reports table.
