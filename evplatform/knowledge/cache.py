"""Query cache for the database search, invalidated when a source version changes (plan F4-10).

A cached result is keyed by the *fingerprint* of the knowledge the answer depends on and by the normalised arguments.
The fingerprint is read from the database on every call (one small query): the id of the current index build and a
hash over every source version and its status. A new index build, a new source version or a status change
(candidate → current, current → superseded, …) gives a new fingerprint, so an older entry can never be served for it.
The time limit is only a bound on memory, not the invalidation rule.

The cache lives in the process (no shared store) and holds only results the tools already return; it never holds
document text (decision D-03). `EV_SEARCH_CACHE=0` turns it off.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

MAX_ENTRIES = 256
TTL_SECONDS = 600

FINGERPRINT_SQL = (
    "SELECT (SELECT id::text FROM knowledge.index_builds WHERE status = 'current'), "
    "       (SELECT md5(coalesce(string_agg(id::text || ':' || status, ',' ORDER BY id), '')) "
    "          FROM source.source_versions)")


def fingerprint(conn: Any) -> str:
    build, versions = conn.execute(FINGERPRINT_SQL).fetchone()
    return f"{build or 'no-build'}/{versions}"


def enabled() -> bool:
    return os.environ.get("EV_SEARCH_CACHE", "1").strip().lower() not in ("0", "false", "off", "no")


class QueryCache:
    def __init__(self, max_entries: int = MAX_ENTRIES, ttl: float = TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self.max_entries, self.ttl, self.clock = max_entries, ttl, clock
        self._data: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    @staticmethod
    def key(fp: str, name: str, args: dict) -> tuple:
        return fp, name, json.dumps(args, sort_keys=True, default=str)

    def get_or_compute(self, conn: Any, name: str, args: dict, compute: Callable[[], dict]) -> dict:
        """The cached result for (fingerprint, name, args), or `compute()` stored under it. The returned result carries
        `cache` = {"status": "hit" | "miss", "fingerprint": …}; errors are never stored."""
        fp = fingerprint(conn)
        k = self.key(fp, name, args)
        now = self.clock()
        with self._lock:
            entry = self._data.get(k)
            if entry and now - entry[0] <= self.ttl:
                self._data.move_to_end(k)
                self.hits += 1
                return dict(copy.deepcopy(entry[1]), cache={"status": "hit", "fingerprint": fp})
            if entry:
                del self._data[k]
        result = compute()
        with self._lock:
            self.misses += 1
            if isinstance(result, dict) and "error" not in result:
                # Entries of an older fingerprint can never be hit again: drop them now.
                for old in [x for x in self._data if x[0] != fp]:
                    del self._data[old]
                self._data[k] = (now, copy.deepcopy(result))
                while len(self._data) > self.max_entries:
                    self._data.popitem(last=False)
        return dict(result, cache={"status": "miss", "fingerprint": fp}) if isinstance(result, dict) else result

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


SEARCH_CACHE = QueryCache()
