"""Run summary.

A handful of counters an operator copies into a ticket, the store counters and
the three busiest buckets.  The text form is the same document with sorted
keys.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache_stats = state["cache"].stats()
    index = state["index"]
    state_counts = {}
    for record in index["records"]:
        state_counts[record["state"]] = state_counts.get(record["state"], 0) + 1
    top_states = [[name, count] for name, count in
                  sorted(state_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": {code: int(count)
                           for code, count in stats.get("reject_reasons", {}).items()},
        "listings": len(index["records"]),
        "items": len(index["vocab"]),
        "asks": int(stats.get("requests", 0)),
        "shown": int(stats.get("hits", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_states": top_states,
        "version": __version__,
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
