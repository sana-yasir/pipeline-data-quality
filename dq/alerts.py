"""Alerting, kept deliberately dull.

One message per run, failures and warnings together, with the numbers in
it. Six separate pings for one broken load is how a channel gets muted.
"""

from __future__ import annotations

import json
import os
import urllib.request


def format_alert(summary: dict) -> str:
    problems = [r for r in summary["results"] if r["status"] != "pass"]
    passed = len(summary["results"]) - len(problems)
    lines = [f"Data quality: {summary['dataset']} — {summary['status'].upper()} ({passed} checks passed)"]
    lines += [f"• [{r['status']}] {r['check']}: {r['message']}" for r in problems]
    return "\n".join(lines)


def send_alert(summary: dict) -> bool:
    text = format_alert(summary)
    url = os.environ.get("DQ_WEBHOOK_URL")
    if not url:
        # No webhook configured is a normal state in dev. Print it rather
        # than pretending an alert went somewhere.
        print(f"\n(no DQ_WEBHOOK_URL set, alert would have said:)\n{text}")
        return False
    request = urllib.request.Request(
        url,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status < 300
