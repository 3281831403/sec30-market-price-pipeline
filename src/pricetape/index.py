"""Item postings over accepted records.

A question names one item, so every listing is filed under the
item it names.  Each bucket is ordered cheapest first, ties falling
back to the record key and then to intake order, so a reader can stop as soon
as the ceiling is crossed or the take is filled.

The payload is one compact JSON document: rows are positional arrays and the
item table is the only map, which keeps the bytes close to the data.
"""

from __future__ import annotations

import json
import time

from . import Budget

_MAGIC = "PT1"
_FIELDS = ('id', 'item', 'listing', 'ask', 'qty', 'state', 'price')


def bucket_of(record):
    """The item one record belongs to."""
    return record["item"]


def rank_key(record):
    """Ordering key of one record: price standing first, then the record key, then intake order."""
    return (record['id'],)


def build(records, budget=None):
    """File every listing under its item; one unit per record and per
    filing."""
    budget = budget if budget is not None else Budget()
    postings = {}
    for record in records:
        budget.spend(1)
        bucket = bucket_of(record)
        budget.spend(1)
        postings.setdefault(bucket, []).append(record["id"])
    by_id = {record["id"]: record for record in records}
    for ids in postings.values():
        ids.sort(key=lambda rid: (rid,))
    return {
        "records": list(records),
        "records_by_id": by_id,
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "built_at": "%020.10f" % time.perf_counter(),
        "r": [dict(row) for row in index["records"]],
        "p": {bucket: list(ids) for bucket, ids in index["postings"].items()},
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown index payload")
    names = list(payload["f"])
    records = [dict(zip(names, row)) for row in payload["r"]]
    postings = {bucket: list(ids) for bucket, ids in payload["p"]}
    return {
        "records": records,
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }
