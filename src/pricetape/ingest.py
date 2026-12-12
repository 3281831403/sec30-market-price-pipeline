"""Intake for market listing snapshots.

One line carries 5 facts between the documented separators:
``ITM-041#a3f19c#12800#3#live``.

The item field is printed the way the caller spelled it, so it is folded to
upper on the way in.

A tap forwards a clipped line now and then when the buffer wraps, so a line is
taken whole or refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import Budget

STATES = ('live', 'sold', 'pulled')

ASK_MAX = 60000
QTY_MAX = 64

_ITEM = re.compile(r"^ITM-\d{3}$", re.I)
_LISTING = re.compile(r"^[0-9a-f]{6}$", re.I)


def score_of(item, listing, ask, qty, state):
    """The asking price of one listing, which is what a buyer sorts by when
    looking for the cheapest offer under a ceiling.
    """
    return ask


def parse(lines, budget=None):
    """Split raw lines into records; returns ``(records, reasons)``."""
    budget = budget if budget is not None else Budget()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        budget.spend(1)
        parts = line.strip().split("#")
        if len(parts) != 5:
            refuse("bad_fields")
            continue
        item, listing, ask, qty, state = parts
        item = item.upper()
        if not _ITEM.match(item):
            refuse("bad_item")
            continue
        listing = listing.lower()
        if not _LISTING.match(listing):
            refuse("bad_listing")
            continue
        if not ask.isdigit():
            refuse("bad_ask")
            continue
        ask = int(ask)
        if not 1 <= ask <= ASK_MAX:
            refuse("bad_ask")
            continue
        if not qty.isdigit():
            refuse("bad_qty")
            continue
        qty = int(qty)
        if not 1 <= qty <= QTY_MAX:
            refuse("bad_qty")
            continue
        if state not in STATES:
            refuse("bad_state")
            continue
        price = score_of(item, listing, ask, qty, state)
        budget.spend(2)
        records.append({
            "id": len(records),
            "item": item,
            "listing": listing,
            "ask": ask,
            "qty": qty,
            "state": state,
            "price": price,
        })
    return records, reasons
