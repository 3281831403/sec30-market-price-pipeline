"""Market listing snapshots.

Targets:
  accuracy      overlap against an independent reading, positions exact
  latency       question units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, index and the reference agree at every capacity;
                a returned list belongs to its caller
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
"""

from __future__ import annotations

import json
import random
import re

from pricetape import pipeline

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



def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert report["listings"] == 46
    assert sum(report["reject_reasons"].values()) == BAD


def test_hit_shape_and_ranking():
    lines = make_lines(12, 120)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[0], FLOORS[0], 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = reference_hits(reference, spec)
    assert isinstance(hits, list)
    assert hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["id"], int) and not isinstance(hit["id"], bool)
        assert hit["item"] == BUCKETS[0]
    assert [sort_key(hit) for hit in hits] == [sort_key(hit) for hit in want]


def test_bound_narrows_the_bucket():
    lines = make_lines(13, 160)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[1], FLOORS[2], 8)
    got = [hit["id"] for hit in pipeline.search(state, spec)["hits"]]
    want = [hit["id"] for hit in reference_hits(reference, spec)]
    assert got == want
    assert all(hit["price"] <= FLOORS[2]
               for hit in pipeline.search(state, spec)["hits"])


def test_broken_lines_stay_out_of_the_payload():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    assert report["listings"] == 24


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 40
    assert isinstance(report["top_states"], list)
    assert len(report["top_states"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
