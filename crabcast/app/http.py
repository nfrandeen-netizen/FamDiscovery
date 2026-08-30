"""Shared HTTP client with retry and a polite user agent."""

from __future__ import annotations

import asyncio
import logging

import httpx

log = logging.getLogger(__name__)

USER_AGENT = (
    "crabcast/1.0 (Northern California crab snaring conditions; "
    "contact via the repository this runs from)"
)

DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
            follow_redirects=True,
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


class UpstreamError(RuntimeError):
    """A public data source was unreachable or returned something unusable."""

    def __init__(self, source: str, detail: str) -> None:
        super().__init__(f"{source}: {detail}")
        self.source = source
        self.detail = detail


async def fetch_text(
    source: str, url: str, params: dict | None = None, attempts: int = 3
) -> str:
    """GET a URL with bounded exponential backoff.

    Retries transient failures (timeouts, connection errors, 5xx). A 4xx is
    reported straight away — retrying a bad station id never helps.
    """
    delay = 1.0
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = await get_client().get(url, params=params)
            if response.status_code >= 500:
                raise UpstreamError(source, f"HTTP {response.status_code}")
            if response.status_code >= 400:
                raise UpstreamError(
                    source, f"HTTP {response.status_code} (not retried)"
                ) from None
            return response.text
        except UpstreamError as exc:
            if "not retried" in exc.detail:
                raise
            last = exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = UpstreamError(source, f"{type(exc).__name__}: {exc}")

        if attempt < attempts:
            log.warning("%s fetch failed (attempt %d/%d): %s", source, attempt, attempts, last)
            await asyncio.sleep(delay)
            delay *= 2

    raise last if last else UpstreamError(source, "unknown failure")


async def fetch_json(
    source: str, url: str, params: dict | None = None, attempts: int = 3
) -> dict:
    import json

    text = await fetch_text(source, url, params=params, attempts=attempts)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise UpstreamError(source, f"invalid JSON: {exc}") from exc
