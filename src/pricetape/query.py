"""Question checking and listing assembly.

A question names one item, a bound on the price and a take.
The check is strict: exactly the three keys, a item shaped like the
ones on the wire, a bound inside the scale and a take inside the documented
window.  A refused question is not a request and moves nothing.

Assembly walks the item bucket, already cheapest first, and stops at
the first listing past the ceiling or once the take is filled.
"""

from __future__ import annotations

import re

from . import Budget
from .ingest import ASK_MAX

TAKE_MAX = 40

_BUCKET = re.compile(r"^ITM-\d{3}$", re.I)

_KEYS = frozenset(("item", "max_price", "limit"))


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if not _KEYS.issubset(spec):
        return False, "bad_fields"
    if set(spec) != _KEYS:
        return False, "bad_fields"
    item = spec["item"]
    if not isinstance(item, str) or not _BUCKET.match(item):
        return False, "bad_item"
    max_price = spec["max_price"]
    if isinstance(max_price, bool) or not isinstance(max_price, int):
        return False, "bad_price"
    if not 0 <= max_price <= ASK_MAX:
        return False, "bad_price"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not 1 <= limit <= TAKE_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record):
    return {"id": record["id"],
        "item": record["item"],
        "listing": record["listing"],
        "ask": record["ask"],
        "qty": record["qty"],
        "state": record["state"],
        "price": record["price"]}


def run(index, cache, spec, budget=None):
    """Assemble the answer for an already checked question."""
    budget = budget if budget is not None else Budget()
    key = (spec["item"], spec["max_price"], spec["limit"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    budget.spend(1)
    records = index["records"]
    limit = spec["limit"]
    max_price = spec["max_price"]
    hits = []
    for rid in index["postings"].get(spec["item"], ()):
        budget.spend(1)
        record = records[rid]
        if record["price"] > max_price:
            break
        hits.append(_hit(record))
        if len(hits) >= limit:
            break
    cache.store(key, hits)
    return hits
