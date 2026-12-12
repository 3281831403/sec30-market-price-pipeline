"""Bounded store for assembled listing lists.

Keys are the triple a caller asks with.  When a new key arrives at a full store
the least recently used resident leaves: a sweep walks one item at a
time, so the question just asked is the one most likely to come back before the
sweep moves on.

A stored list is never handed out by reference.  Every fetch returns fresh
dicts, which keeps a caller that edits its result from poisoning the next
answer, and the store itself never holds a list a caller still owns.
"""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return deepcopy(self._data[key])
        self.misses += 1
        return None

    def store(self, key, hits):
        if self.capacity <= 0:
            return
        if key in self._data:
            self._data.move_to_end(key)
        else:
            while len(self._data) >= self.capacity:
                self._data.popitem(last=False)
        self._data[key] = deepcopy(hits)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
