"""The aggregator: pull every source, build snapshots, produce a verdict.

This is where partial failure is handled, and handling it well is most of the
job. Five independent public services feed this app and on any given morning
one of them will be down, a buoy will have lost its wave sensor, or a river
gauge will be reporting ice. None of that should produce an error page. The
rules are:

* Fetch everything concurrently; never let one slow source hold up the others.
* Prefer the buoy for "right now" — it is a measurement, not a model — and
  fall back to the forecast grid where the buoy is silent.
* Record where every number came from, and report which sources failed, so the
  UI can be honest instead of confident.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import regulations
from .astronomy import moon_info, sun_times
from .scoring import Rating, Snapshot, Window, find_windows, rate, compass_point
from .sources import demo as demo_source
from .sources import ndbc, noaa_tides, open_meteo, usgs
from .sources.noaa_tides import TideSeries

log = logging.getLogger(__name__)

PACIFIC = ZoneInfo("America/Los_Angeles")


def demo_mode() -> bool:
    """Offline mode, for trying the app or running the tests without network."""
    return os.environ.get("CRABCAST_DEMO", "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class SourceStatus:
    name: str
    ok: bool
    detail: str = ""
    age_seconds: float | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "age_minutes": (
                round(self.age_seconds / 60, 1) if self.age_seconds is not None else None
            ),
        }


@dataclass
class SpotData:
    """Raw upstream data for one spot, with whatever failed marked as such."""

    tides: TideSeries | None = None
    buoy: ndbc.BuoyObservation | None = None
    forecast: open_meteo.HourlySeries | None = None
    river: usgs.RiverReading | None = None
    statuses: list[SourceStatus] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.tides is not None or self.forecast is not None or self.buoy is not None


async def _gather_sources(spot, days: int) -> SpotData:
    """Fetch every upstream for a spot concurrently, tolerating failures."""
    data = SpotData()

    if demo_mode():
        start = datetime.now(PACIFIC).date() - timedelta(days=1)
        data.tides = demo_source.demo_tide_series(spot.tide_station, start, days + 2)
        data.buoy = demo_source.demo_buoy_observation(spot.buoy_id)
        data.forecast = demo_source.demo_forecast(spot.lat, spot.lon, days)
        if spot.river_gauge:
            data.river = demo_source.demo_river_reading(spot.river_gauge)
        data.statuses = [
            SourceStatus(
                "Synthetic demo data — no live source was contacted",
                True,
                "Offline mode: NOAA, NDBC, USGS and Open-Meteo were not called.",
                0,
            )
        ]
        return data

    tasks = {
        "tides": noaa_tides.get_tide_series(spot.tide_station, days=days + 2),
        "buoy": ndbc.get_observation(spot.buoy_id),
        "forecast": open_meteo.get_forecast(spot.lat, spot.lon, days=days),
    }
    if spot.river_gauge:
        tasks["river"] = usgs.get_river_reading(spot.river_gauge)

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)

    labels = {
        "tides": f"NOAA tide station {spot.tide_station}",
        "buoy": f"NDBC buoy {spot.buoy_id}",
        "forecast": "Open-Meteo marine & weather",
        "river": f"USGS gauge {spot.river_gauge}",
    }

    for name, result in zip(tasks, results):
        if isinstance(result, Exception):
            log.warning("source %s failed for %s: %s", name, spot.id, result)
            data.statuses.append(SourceStatus(labels[name], False, str(result)))
            continue
        value, age = result
        setattr(data, name, value)
        data.statuses.append(SourceStatus(labels[name], True, "", age))

    # Station water temperature is a bonus reading, separate from tides.
    if data.buoy is not None and data.buoy.water_temp_f is None:
        try:
            temp, _ = await noaa_tides.get_water_temp_f(spot.tide_station)
            if temp is not None:
                data.buoy.water_temp_f = temp
        except Exception:
            pass

    return data


def _snapshot_at(spot, when: datetime, data: SpotData, *, prefer_buoy: bool) -> Snapshot:
    """Assemble one instant from whichever sources have something to say.

    ``prefer_buoy`` is set only for the current hour. A buoy measurement beats a
    model hindcast for right now, and is meaningless for Saturday.
    """
    snap = Snapshot(spot=spot, when=when)
    provenance: dict[str, str] = {}

    forecast_row = data.forecast.at(when) if data.forecast else {}

    def take(field_name: str, forecast_key: str, source_label: str = "forecast"):
        value = forecast_row.get(forecast_key)
        if value is not None:
            setattr(snap, field_name, value)
            provenance[field_name] = source_label

    take("wave_height_ft", "wave_height")
    take("swell_period_s", "swell_wave_period")
    take("swell_direction_deg", "swell_wave_direction")
    take("swell_height_ft", "swell_wave_height")
    take("wind_wave_height_ft", "wind_wave_height")
    take("water_temp_f", "sea_surface_temperature")
    take("wind_speed_mph", "wind_speed_10m")
    take("wind_gust_mph", "wind_gusts_10m")
    take("wind_direction_deg", "wind_direction_10m")
    take("air_temp_f", "temperature_2m")
    take("precipitation_in", "precipitation")
    take("precipitation_probability", "precipitation_probability")
    take("cloud_cover_pct", "cloud_cover")
    take("visibility_mi", "visibility")
    take("pressure_hpa", "surface_pressure")

    if snap.swell_period_s is None:
        take("swell_period_s", "wave_period")
    if snap.swell_direction_deg is None:
        take("swell_direction_deg", "wave_direction")

    if prefer_buoy and data.buoy is not None:
        buoy = data.buoy
        overrides = {
            "wave_height_ft": buoy.wave_height_ft,
            "swell_period_s": buoy.swell_period_s or buoy.dominant_period_s,
            "swell_direction_deg": buoy.swell_direction_deg or buoy.mean_wave_direction_deg,
            "swell_height_ft": buoy.swell_height_ft,
            "wind_wave_height_ft": buoy.wind_wave_height_ft,
            "wind_speed_mph": buoy.wind_speed_mph,
            "wind_gust_mph": buoy.wind_gust_mph,
            "wind_direction_deg": buoy.wind_direction_deg,
            "water_temp_f": buoy.water_temp_f,
            "air_temp_f": buoy.air_temp_f,
            "pressure_hpa": buoy.pressure_hpa,
            "pressure_tendency_hpa": buoy.pressure_tendency_hpa,
        }
        for name, value in overrides.items():
            if value is not None:
                setattr(snap, name, value)
                provenance[name] = f"buoy {buoy.station_id}"

    if data.tides is not None:
        try:
            snap.tide = data.tides.state_at(when)
            provenance["tide"] = f"NOAA {data.tides.station_id}"
        except Exception:
            snap.tide = None

    if data.river is not None and data.river.discharge_cfs is not None:
        snap.river_discharge_cfs = data.river.discharge_cfs
        provenance["river_discharge_cfs"] = f"USGS {data.river.site_id}"

    snap.provenance = provenance
    return snap


def _hourly_range(now: datetime, hours: int) -> list[datetime]:
    top_of_hour = now.replace(minute=0, second=0, microsecond=0)
    return [top_of_hour + timedelta(hours=i) for i in range(hours)]


async def get_spot_conditions(spot, *, days: int = 5, now: datetime | None = None) -> dict:
    """The full picture for one spot: now, hourly ahead, windows, tides, rules."""
    now = now or datetime.now(PACIFIC)
    data = await _gather_sources(spot, days)

    if not data.usable:
        return {
            "spot": spot.to_dict(),
            "generated_at": now.isoformat(),
            "demo": demo_mode(),
            "error": "Every upstream data source failed. Try again shortly.",
            "sources": [s.to_dict() for s in data.statuses],
        }

    current_snapshot = _snapshot_at(spot, now, data, prefer_buoy=True)
    current = rate(current_snapshot)

    hourly_ratings: list[Rating] = []
    for when in _hourly_range(now, days * 24):
        snapshot = _snapshot_at(spot, when, data, prefer_buoy=False)
        if snapshot.wave_height_ft is None and snapshot.tide is None:
            continue
        hourly_ratings.append(rate(snapshot))

    windows = find_windows(hourly_ratings)

    today = now.date()
    sun = sun_times(today, spot.lat, spot.lon)
    moon = moon_info(now)

    tide_events = []
    if data.tides is not None:
        tide_events = [
            e.to_dict()
            for e in data.tides.events_between(now - timedelta(hours=6), now + timedelta(days=days))
        ]

    tide_curve = []
    if data.tides is not None:
        cursor = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=6)
        for _ in range(int(days * 24) + 6):
            try:
                tide_curve.append(
                    {"time": cursor.isoformat(), "height_ft": round(data.tides.height_at(cursor), 2)}
                )
            except Exception:
                break
            cursor += timedelta(hours=1)

    return {
        "spot": spot.to_dict(),
        "generated_at": now.isoformat(),
        "demo": demo_mode(),
        "current": current.to_dict(),
        "current_detail": _current_detail(current_snapshot),
        "hourly": [r.to_dict() for r in hourly_ratings],
        "windows": [w.to_dict() for w in windows[:8]],
        "tides": {
            "station": spot.tide_station,
            "station_name": _station_name(spot.tide_station),
            "is_reference": spot.tide_station_is_reference,
            "events": tide_events,
            "curve": tide_curve,
        },
        # Sun events are computed in UTC; everything user-facing in this app
        # is Pacific, so convert once here rather than in the browser.
        "sun": _sun_dict(sun),
        # One entry per day covered by the charts, so the browser can shade
        # night without reimplementing the solar equations.
        "sun_days": [
            {"date": day.isoformat(), **_sun_dict(sun_times(day, spot.lat, spot.lon))}
            for day in (today + timedelta(days=offset) for offset in range(-1, days + 2))
        ],
        "moon": {
            "phase": moon.phase_name,
            "illumination": round(moon.illumination, 3),
            "age_days": round(moon.age_days, 1),
        },
        "regulations": regulations.regulations_for_spot(spot, today),
        "sources": [s.to_dict() for s in data.statuses],
    }


def _sun_dict(sun) -> dict:
    """Sun events as Pacific ISO strings, or None where the sun never gets there."""
    return {
        name: (value.astimezone(PACIFIC).isoformat() if value else None)
        for name, value in (
            ("sunrise", sun.sunrise),
            ("sunset", sun.sunset),
            ("dawn", sun.dawn),
            ("dusk", sun.dusk),
        )
    }


def _station_name(station_id: str) -> str:
    from .spots import TIDE_STATIONS

    return TIDE_STATIONS.get(station_id, station_id)


def _current_detail(snap: Snapshot) -> dict:
    """The raw numbers behind the current score, for the observations panel."""

    def rounded(value, digits=1):
        return round(value, digits) if isinstance(value, (int, float)) else None

    return {
        "wave_height_ft": rounded(snap.wave_height_ft),
        "effective_surf_ft": rounded(snap.effective_surf_ft),
        "swell_period_s": rounded(snap.swell_period_s),
        "swell_direction_deg": rounded(snap.swell_direction_deg, 0),
        "swell_direction": compass_point(snap.swell_direction_deg),
        "wind_speed_mph": rounded(snap.wind_speed_mph),
        "wind_gust_mph": rounded(snap.wind_gust_mph),
        "wind_direction_deg": rounded(snap.wind_direction_deg, 0),
        "wind_direction": compass_point(snap.wind_direction_deg),
        "water_temp_f": rounded(snap.water_temp_f),
        "air_temp_f": rounded(snap.air_temp_f),
        "pressure_hpa": rounded(snap.pressure_hpa),
        "pressure_tendency_hpa": rounded(snap.pressure_tendency_hpa),
        "precipitation_in": rounded(snap.precipitation_in, 3),
        "visibility_mi": rounded(snap.visibility_mi),
        "cloud_cover_pct": rounded(snap.cloud_cover_pct, 0),
        "tide": snap.tide.to_dict() if snap.tide else None,
        "light": snap.light,
        "provenance": snap.provenance,
    }


async def rank_spots(spots, *, now: datetime | None = None, days: int = 2) -> list[dict]:
    """Score every spot right now, best first — the "where should I go" view."""
    now = now or datetime.now(PACIFIC)

    async def one(spot):
        try:
            data = await _gather_sources(spot, days)
            if not data.usable:
                return None
            snapshot = _snapshot_at(spot, now, data, prefer_buoy=True)
            rating = rate(snapshot)

            best_window = None
            hourly = []
            for when in _hourly_range(now, days * 24):
                s = _snapshot_at(spot, when, data, prefer_buoy=False)
                if s.wave_height_ft is None and s.tide is None:
                    continue
                hourly.append(rate(s))
            windows = find_windows(hourly)
            if windows:
                best_window = windows[0].to_dict()

            return {
                "spot": spot.to_dict(),
                "rating": rating.to_dict(),
                "headline": rating.headline,
                "best_window": best_window,
            }
        except Exception as exc:
            log.warning("ranking failed for %s: %s", spot.id, exc)
            return None

    results = await asyncio.gather(*(one(s) for s in spots))
    ranked = [r for r in results if r is not None]
    ranked.sort(key=lambda r: r["rating"]["score"], reverse=True)
    return ranked
