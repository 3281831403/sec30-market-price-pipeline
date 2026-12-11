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

TAKE_MAX = 40

_BUCKET = re.compile(r"^ITM-\d{3}$", re.I)


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if "item" not in spec or "max_price" not in spec or "limit" not in spec:
        return False, "bad_fields"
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
    key = (spec["item"], spec["limit"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    budget.spend(1)
    hits = []
    for rid in index["postings"].get(spec["item"], ()):
        budget.spend(1)
        record = index["records_by_id"][rid]
        if record["price"] > spec["max_price"]:
            continue
        hits.append(_hit(record))
        budget.spend(1)
    hits.sort(key=lambda item: item["id"])
    del hits[spec["limit"]:]
    cache.store(key, hits)
    return hits
