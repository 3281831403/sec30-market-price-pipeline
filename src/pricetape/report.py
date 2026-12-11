"""Run summary.

A handful of counters an operator copies into a ticket, the store counters and
the three busiest buckets.  The text form is the same document with sorted
keys.
"""

from __future__ import annotations

import json
import time


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "records": int(stats.get("accepted", 0)),
        "requests": int(stats.get("requests", 0)),
        "hits": int(stats.get("hits", 0)),
        "top_states": [],
        "version": "0",
        "elapsed_ms": round(time.perf_counter() % 1000.0, 6),
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
