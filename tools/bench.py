"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pricetape import Budget, index, pipeline  # noqa: E402

NAME = "sec30-market-price-pipeline"
CORPUS = 380
BAD = 24
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300

ACC_MIN = 0.95
QOPS_MAX = 243
QOPS_ONE_MAX = 86
WARM_RATIO_MAX = 0.05
BYTES_MAX = 18262
BUILD_MAX = 1895
LARGE_QOPS_MAX = 2738
LARGE_MEM_MAX = 2067919
ACCEPTED = 356
LARGE_ACCEPTED = 3560

CAPACITIES = (0, 2, 4, 6)

ITEMS = ('ITM-041', 'ITM-118', 'ITM-203', 'ITM-256', 'ITM-310', 'ITM-377', 'ITM-402', 'ITM-455')
BUCKETS = ITEMS  # the buckets a question may name
FLOORS = (500, 1500, 6000, 30000)
TAKE_MAX = 40
PRICES = (90, 140, 210, 260, 340, 430, 520, 640, 780, 950, 1200, 1500, 1900, 2400, 3100, 4200, 5600, 7400, 9800, 13000, 17500, 24000, 33000, 45000)
STATES = ("live", "sold", "pulled")



BAD_LINES = [
    'no-hashes-here',
    'ITM-041#a3f19c#12800#3',
    'ITM-041#a3f19c#12800#3#live#extra',
    'ITM-41#a3f19c#12800#3#live',
    'ITM-0411#a3f19c#12800#3#live',
    'ITM_041#a3f19c#12800#3#live',
    'ITM-041#a3f1c#12800#3#live',
    'ITM-041#a3f19z#12800#3#live',
    'ITM-041#A3F19Z#12800#3#live',
    'ITM-041#a3f19c1#12800#3#live',
    'ITM-041#a3f19c#0#3#live',
    'ITM-041#a3f19c#60001#3#live',
    'ITM-041#a3f19c#12x00#3#live',
    'ITM-041#a3f19c#12800#0#live',
    'ITM-041#a3f19c#12800#65#live',
    'ITM-041#a3f19c#12800#3#',
    'ITM-041#a3f19c#12800#3#reserved',
    'ITM-041#a3f19c#12800#3#Live',
    'ITM-041#a3f19c#12800#3#SOLD',
    'ITM-041#a3f19c#12800#-3#live',
    '#a3f19c#12800#3#live',
    'ITM-041##12800#3#live',
    'ITM-041#a3f19c#-5#3#live',
    'ITM-041#a3f19c#12800#3#live;#',
]

MALFORMED = BAD_LINES * 2

_ITEM = re.compile(r"^ITM-\d{3}$", re.I)
_LISTING = re.compile(r"^[0-9a-f]{6}$", re.I)

FIELDS = ('id', 'item', 'listing', 'ask', 'qty', 'state', 'price')

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "listings",
    "items",
    "asks",
    "shown",
    "cache_hits",
    "cache_misses",
    "top_states",
    "version",
}

CODES = ('bad_fields', 'bad_item', 'bad_listing', 'bad_ask', 'bad_qty', 'bad_state')


def make_lines(seed, n):
    """Deterministic batch of well formed 市场挂单行情 records."""
    rng = random.Random(seed)

    def vary(text, lower=True):
        if rng.random() < 0.10:
            return text.lower() if lower else text.upper()
        return text

    
    out = []
    for _ in range(n):
        
        out.append("%s#%s#%s#%s#%s" % (vary(rng.choice(ITEMS), True), "%06x" % rng.randint(0, 0xffffff), str(rng.choice(PRICES)), str(rng.randint(1, 64)), rng.choice(STATES)))
    return out


def bad_lines():
    """Broken lines spread over the six refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def case_variant(seed, n):
    """The batch with the bucket field spelled the other way."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split("#")
        parts[0] = parts[0].lower()
        out.append("#".join(parts))
    return out


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("#")
        if len(parts) != 5:
            continue
        item, listing, ask, qty, state = parts
        item = item.upper()
        if not _ITEM.match(item):
            continue
        listing = listing.lower()
        if not _LISTING.match(listing):
            continue
        if not (ask.isdigit()):
            continue
        ask = int(ask)
        if not 1 <= ask <= 60000:
            continue
        if not (qty.isdigit()):
            continue
        qty = int(qty)
        if not 1 <= qty <= 64:
            continue
        if state not in STATES:
            continue
        price = ask
        records.append({
            "id": len(records),
            "item": item,
            "listing": listing,
            "ask": ask,
            "qty": qty,
            "state": state,
            "price": price,
        })
    return records


def sort_key(row):
    return (row['price'], row['listing'], row['id'])


def reference_hits(records, spec):
    hits = [
        {name: row[name] for name in FIELDS}
        for row in records
        if row["item"] == spec["item"]
        and row["price"] <= spec["max_price"]
    ]
    hits.sort(key=sort_key)
    return hits[: spec["limit"]]


def spec_at(bucket, bound, take):
    return {"item": bucket, "max_price": bound, "limit": take}


def make_specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(BUCKETS), rng.choice(FLOORS), take)
            for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"item": BUCKETS[0], "max_price": FLOORS[1]},
    {"item": BUCKETS[0], "max_price": FLOORS[1], "limit": 5, "extra": 1},
    {"item": "", "max_price": FLOORS[1], "limit": 5},
    {"item": "nope", "max_price": FLOORS[1], "limit": 5},
    {"item": BUCKETS[0], "max_price": FLOORS[1], "limit": 0},
    {"item": BUCKETS[0], "max_price": FLOORS[1], "limit": TAKE_MAX + 1},
    {"item": BUCKETS[0], "max_price": -1, "limit": 5},
    {"item": BUCKETS[0], "max_price": 60001, "limit": 5},
    {"item": BUCKETS[0], "max_price": True, "limit": 5},
    {"item": BUCKETS[0], "max_price": FLOORS[1], "limit": True},
    {"item": 7, "max_price": FLOORS[1], "limit": 5},
]



def rows():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    budget = Budget()
    state = pipeline.build(lines, capacity=CAPACITY, budget=budget)
    out.append(("intake units", budget.units, "<=", BUILD_MAX))
    report = pipeline.summarize(state)
    out.append(("accepted lines", report.get("accepted", -1), "==", ACCEPTED))
    out.append(("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX))

    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("question units", asked["budget"].units, "<=", QOPS_MAX))

    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(32, QUERIES, take=1):
        pipeline.search(tight, spec)
    out.append(("take1 units", tight["budget"].units, "<=", QOPS_ONE_MAX))

    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = [spec_at(BUCKETS[i % 3], FLOORS[i % 4], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", WARM_RATIO_MAX))
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(reference_hits(reference, spec)))
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.build(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(f1(pipeline.search(large, spec)["hits"],
                               reference_hits(large_reference, spec)))
    out.append(("tenfold overlap",
                round(sum(large_scores) / len(large_scores), 4), ">=", ACC_MIN))
    out.append(("tenfold units", large["budget"].units, "<=", LARGE_QOPS_MAX))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.build(memory_lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LARGE_MEM_MAX))

    faulty = pipeline.build(bad_lines())
    out.append(("faulty refused", pipeline.summarize(faulty).get("rejected", -1),
                "==", BAD))

    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("same payload",
                1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
                "==", 1))
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
                "==", 1))
    out.append(("summary keys", len(pipeline.summarize(one)), "==", 11))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
