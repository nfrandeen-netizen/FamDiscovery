"""Partial failure and caching.

Five public services feed this app and on any given morning one of them is
down. None of that should produce an error page, and none of it should be
hidden from the user either.
"""

import asyncio
from datetime import datetime, timedelta

import pytest

from app import conditions as conditions_module
from app.cache import TTLCache
from app.conditions import SpotData, _snapshot_at, get_spot_conditions
from app.sources.ndbc import BuoyObservation
from app.sources.noaa_tides import PACIFIC, TideEvent, TideSeries
from app.sources.open_meteo import parse_hourly
from app.spots import get_spot


# --- cache -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_serves_a_fresh_value_without_refetching():
    cache = TTLCache()
    calls = []

    async def fetch():
        calls.append(1)
        return "value"

    first, age = await cache.get_or_fetch("k", 60, fetch)
    second, _ = await cache.get_or_fetch("k", 60, fetch)

    assert first == second == "value"
    assert len(calls) == 1
    assert age == 0.0


@pytest.mark.asyncio
async def test_cache_refetches_once_the_ttl_expires():
    cache = TTLCache()
    calls = []

    async def fetch():
        calls.append(1)
        return len(calls)

    await cache.get_or_fetch("k", 0.01, fetch)
    await asyncio.sleep(0.02)
    value, _ = await cache.get_or_fetch("k", 0.01, fetch)

    assert value == 2


@pytest.mark.asyncio
async def test_cache_serves_stale_data_when_a_refresh_fails():
    """A forty-minute-old buoy reading beats an error page, as long as the UI
    says how old it is."""
    cache = TTLCache()
    state = {"fail": False}

    async def fetch():
        if state["fail"]:
            raise RuntimeError("buoy offline")
        return "good"

    await cache.get_or_fetch("k", 0.01, fetch)
    await asyncio.sleep(0.02)
    state["fail"] = True

    value, age = await cache.get_or_fetch("k", 0.01, fetch)
    assert value == "good"
    assert age > 0


@pytest.mark.asyncio
async def test_cache_raises_when_it_has_nothing_stale_to_fall_back_on():
    cache = TTLCache()

    async def fetch():
        raise RuntimeError("nothing cached")

    with pytest.raises(RuntimeError):
        await cache.get_or_fetch("k", 60, fetch)


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_fetch():
    """Ten page views must not become ten requests to a free public service."""
    cache = TTLCache()
    calls = []

    async def fetch():
        calls.append(1)
        await asyncio.sleep(0.02)
        return "value"

    results = await asyncio.gather(*(cache.get_or_fetch("k", 60, fetch) for _ in range(10)))

    assert len(calls) == 1
    assert all(value == "value" for value, _ in results)


# --- snapshot assembly -------------------------------------------------------


def build_data(with_buoy=True, with_forecast=True, with_tides=True):
    data = SpotData()
    now = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0)

    if with_buoy:
        data.buoy = BuoyObservation(
            station_id="46013",
            observed_at=now,
            wave_height_ft=3.0,
            swell_period_s=12.0,
            swell_direction_deg=300.0,
            wind_speed_mph=9.0,
            wind_direction_deg=310.0,
            water_temp_f=52.0,
        )
    if with_forecast:
        data.forecast = parse_hourly("f", {
            "hourly_units": {"wave_height": "ft", "wind_speed_10m": "mp/h",
                             "sea_surface_temperature": "°F"},
            "hourly": {
                "time": [(now + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(6)],
                "wave_height": [9.0] * 6,
                "wind_speed_10m": [25.0] * 6,
                "sea_surface_temperature": [60.0] * 6,
            },
        })
    if with_tides:
        data.tides = TideSeries("9415020", [
            TideEvent(now - timedelta(hours=3), 5.0, "H"),
            TideEvent(now + timedelta(hours=3), 0.5, "L"),
            TideEvent(now + timedelta(hours=9), 5.2, "H"),
        ], [])
    return data


def test_current_hour_prefers_the_buoy_measurement_over_the_model():
    """The buoy is measuring the water; the model is guessing at it."""
    spot = get_spot("bodega-head")
    now = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0)

    snapshot = _snapshot_at(spot, now, build_data(), prefer_buoy=True)

    assert snapshot.wave_height_ft == 3.0        # buoy, not the model's 9.0
    assert snapshot.wind_speed_mph == 9.0
    assert snapshot.provenance["wave_height_ft"] == "buoy 46013"


def test_future_hours_use_the_forecast_not_the_buoy():
    """A buoy reading says nothing about Saturday."""
    spot = get_spot("bodega-head")
    later = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=4)

    snapshot = _snapshot_at(spot, later, build_data(), prefer_buoy=False)

    assert snapshot.wave_height_ft == 9.0
    assert snapshot.provenance["wave_height_ft"] == "forecast"


def test_forecast_fills_the_gaps_a_broken_buoy_leaves():
    """A buoy that has lost its wave sensor should not blank out the surf."""
    spot = get_spot("bodega-head")
    data = build_data()
    data.buoy.wave_height_ft = None
    data.buoy.swell_period_s = None
    now = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0)

    snapshot = _snapshot_at(spot, now, data, prefer_buoy=True)

    assert snapshot.wave_height_ft == 9.0
    assert snapshot.provenance["wave_height_ft"] == "forecast"
    assert snapshot.wind_speed_mph == 9.0  # the buoy still had wind


def test_snapshot_survives_losing_the_tide_station():
    spot = get_spot("bodega-head")
    now = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0)

    snapshot = _snapshot_at(spot, now, build_data(with_tides=False), prefer_buoy=True)

    assert snapshot.tide is None
    assert snapshot.wave_height_ft is not None


# --- whole-request degradation ----------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_source_is_reported_but_does_not_break_the_page(monkeypatch, demo_env):
    """Losing the river gauge should cost you the runoff factor, nothing else."""
    from app.conditions import SourceStatus

    real_gather = conditions_module._gather_sources

    async def gather_without_river(spot, days):
        data = await real_gather(spot, days)
        data.river = None
        data.statuses.append(SourceStatus("USGS gauge 11477000", False, "connection refused"))
        return data

    monkeypatch.setattr(conditions_module, "_gather_sources", gather_without_river)

    payload = await get_spot_conditions(get_spot("centerville-beach"), days=1)

    assert "error" not in payload
    assert payload["current"]["score"] >= 0
    runoff = next(f for f in payload["current"]["factors"] if f["key"] == "runoff")
    assert runoff["available"] is False
    assert any(not s["ok"] for s in payload["sources"])


@pytest.mark.asyncio
async def test_total_upstream_failure_returns_an_honest_error(monkeypatch, demo_env):
    """When there is genuinely nothing, say so. An empty page reads as flat calm."""

    async def gather_nothing(spot, days):
        from app.conditions import SourceStatus

        data = SpotData()
        data.statuses = [SourceStatus("everything", False, "network down")]
        return data

    monkeypatch.setattr(conditions_module, "_gather_sources", gather_nothing)

    payload = await get_spot_conditions(get_spot("salt-point"), days=1)

    assert "error" in payload
    assert "current" not in payload
    assert payload["sources"][0]["ok"] is False
