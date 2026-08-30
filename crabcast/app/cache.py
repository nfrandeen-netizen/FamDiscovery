"""A small async TTL cache.

Every upstream here is a free public service (NOAA, NDBC, USGS, Open-Meteo).
Caching is partly about latency and mostly about being a good citizen: a buoy
updates every ten minutes and tide predictions are fixed for the day, so there
is no reason to re-request them per page view.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable


@dataclass
class _Entry:
    value: Any
    expires_at: float
    stored_at: float


class TTLCache:
    """Async cache with per-key locking and stale-on-error fallback.

    Two behaviours matter for this app:

    * Concurrent requests for the same key wait on one in-flight fetch rather
      than stampeding the upstream.
    * If a refresh fails but we still hold an expired value, we serve the stale
      value instead of failing the whole page. A forty-minute-old buoy reading
      is far more useful than an error, as long as the UI says how old it is.
    """

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def _lock_for(self, key: str) -> asyncio.Lock:
        async with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    async def get_or_fetch(
        self,
        key: str,
        ttl_seconds: float,
        fetch: Callable[[], Awaitable[Any]],
        *,
        serve_stale_on_error: bool = True,
    ) -> tuple[Any, float]:
        """Return ``(value, age_seconds)``.

        ``age_seconds`` is how long ago the value was actually fetched, which
        the UI surfaces so nobody trusts a stale wave height.
        """
        now = time.time()
        entry = self._entries.get(key)
        if entry is not None and entry.expires_at > now:
            return entry.value, now - entry.stored_at

        lock = await self._lock_for(key)
        async with lock:
            # Another waiter may have refreshed it while we queued.
            now = time.time()
            entry = self._entries.get(key)
            if entry is not None and entry.expires_at > now:
                return entry.value, now - entry.stored_at

            try:
                value = await fetch()
            except Exception:
                if serve_stale_on_error and entry is not None:
                    return entry.value, time.time() - entry.stored_at
                raise

            now = time.time()
            self._entries[key] = _Entry(
                value=value, expires_at=now + ttl_seconds, stored_at=now
            )
            return value, 0.0

    def invalidate(self, key: str | None = None) -> None:
        if key is None:
            self._entries.clear()
        else:
            self._entries.pop(key, None)

    def stats(self) -> dict:
        now = time.time()
        return {
            "entries": len(self._entries),
            "keys": sorted(self._entries),
            "fresh": sum(1 for e in self._entries.values() if e.expires_at > now),
        }


CACHE = TTLCache()
