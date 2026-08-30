"""Deterministic synthetic data for offline mode.

Set ``CRABCAST_DEMO=1`` and the app runs with no network at all: every source
is replaced with a plausible, seeded simulation of the same shape. This exists
for three reasons — you can try the app before deciding whether you want it,
the test suite can exercise the whole stack end to end, and a development
machine behind a firewall is not a dead end.

The simulation is not a forecast. It is a physically-shaped fake: a semidiurnal
tide with a spring/neap envelope, a swell event that builds and decays over a
few days, an afternoon sea breeze and a seasonal water temperature. Nothing
here should ever be mistaken for real conditions, so the API flags every demo
response and the UI shows a banner.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .noaa_tides import TideEvent, TidePoint, TideSeries
from .ndbc import BuoyObservation
from .open_meteo import HourlySeries
from .usgs import RiverReading

PACIFIC = ZoneInfo("America/Los_Angeles")

# Principal lunar semidiurnal constituent: two highs every 24h50m.
M2_PERIOD_HOURS = 12.4206
# Spring/neap beat against the solar constituent.
SPRING_NEAP_PERIOD_HOURS = 14.765 * 24


def _seed(*parts: str) -> float:
    """Stable 0..1 value from arbitrary strings, so demo data is reproducible."""
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def _hours_since_epoch(when: datetime) -> float:
    epoch = datetime(2020, 1, 1, tzinfo=PACIFIC)
    return (when - epoch).total_seconds() / 3600


def tide_height_ft(station_id: str, when: datetime) -> float:
    """Semidiurnal tide with a spring/neap envelope, in feet above MLLW."""
    phase_offset = _seed("tide", station_id) * M2_PERIOD_HOURS
    t = _hours_since_epoch(when) + phase_offset

    spring_neap = 0.72 + 0.28 * math.cos(2 * math.pi * t / SPRING_NEAP_PERIOD_HOURS)
    principal = math.cos(2 * math.pi * t / M2_PERIOD_HOURS)
    # A diurnal inequality, which is pronounced on this coast: the two daily
    # highs are noticeably unequal.
    diurnal = 0.35 * math.cos(2 * math.pi * t / 24.84)

    mean_level = 3.2
    amplitude = 2.6 * spring_neap
    return mean_level + amplitude * principal + amplitude * diurnal


def demo_tide_series(station_id: str, start: date, days: int = 7) -> TideSeries:
    begin = datetime(start.year, start.month, start.day, tzinfo=PACIFIC)
    end = begin + timedelta(days=days)

    curve: list[TidePoint] = []
    when = begin
    while when <= end:
        curve.append(TidePoint(time=when, height_ft=tide_height_ft(station_id, when)))
        when += timedelta(hours=1)

    # Find turning points at 10-minute resolution for the high/low list.
    events: list[TideEvent] = []
    step = timedelta(minutes=10)
    when = begin + step
    while when < end:
        before = tide_height_ft(station_id, when - step)
        here = tide_height_ft(station_id, when)
        after = tide_height_ft(station_id, when + step)
        if here > before and here >= after:
            events.append(TideEvent(time=when, height_ft=here, kind="H"))
        elif here < before and here <= after:
            events.append(TideEvent(time=when, height_ft=here, kind="L"))
        when += step

    return TideSeries(station_id, events, curve)


def _swell_state(buoy_or_spot: str, when: datetime) -> tuple[float, float, float]:
    """(wave height ft, period s, direction deg) for a synthetic swell field.

    Two overlapping swell trains with different beat periods, so the surf
    builds and drops over days rather than oscillating predictably.
    """
    t = _hours_since_epoch(when)
    a = _seed("swellA", buoy_or_spot) * 100
    b = _seed("swellB", buoy_or_spot) * 100

    long_train = 3.4 + 2.6 * math.sin(2 * math.pi * (t + a) / 96)
    short_train = 1.4 + 1.2 * math.sin(2 * math.pi * (t + b) / 37)
    height = max(0.6, long_train + short_train * 0.6)

    period = 9.5 + 4.5 * math.sin(2 * math.pi * (t + a) / 96)
    period = max(5.0, period)

    direction = 300 + 25 * math.sin(2 * math.pi * (t + b) / 140)
    return height, period, direction % 360


def _wind_state(spot_key: str, when: datetime, lat: float, lon: float) -> tuple[float, float]:
    """(speed mph, direction deg) with the afternoon NW sea breeze this coast runs on."""
    t = _hours_since_epoch(when)
    local_hour = when.astimezone(PACIFIC).hour + when.astimezone(PACIFIC).minute / 60

    # Sea breeze peaks late afternoon, calmest around dawn.
    diurnal = 6.0 + 7.0 * math.sin(math.pi * max(0.0, (local_hour - 8) / 12))
    synoptic = 4.0 + 4.0 * math.sin(2 * math.pi * (t + _seed("wind", spot_key) * 80) / 71)
    speed = max(1.0, diurnal + synoptic - 4.0)

    # Predominantly NW onshore by day; drifts offshore overnight.
    direction = 320 if 9 <= local_hour <= 20 else 70
    return speed, float(direction)


def _water_temp_f(lat: float, when: datetime) -> float:
    day_of_year = when.timetuple().tm_yday
    seasonal = 52.0 + 4.0 * math.sin(2 * math.pi * (day_of_year - 100) / 365)
    latitude_adjust = (40.0 - lat) * 0.5  # a touch warmer to the south
    return seasonal + latitude_adjust


def _air_temp_f(lat: float, when: datetime) -> float:
    local_hour = when.astimezone(PACIFIC).hour
    day_of_year = when.timetuple().tm_yday
    seasonal = 55.0 + 8.0 * math.sin(2 * math.pi * (day_of_year - 100) / 365)
    diurnal = 6.0 * math.sin(math.pi * max(0.0, (local_hour - 6) / 14))
    return seasonal + diurnal - (lat - 38.0) * 0.8


def demo_buoy_observation(station_id: str, now: datetime | None = None) -> BuoyObservation:
    now = now or datetime.now(PACIFIC)
    height, period, direction = _swell_state(station_id, now)
    speed, wind_dir = _wind_state(station_id, now, 39.0, -123.9)

    return BuoyObservation(
        station_id=station_id,
        observed_at=now.replace(minute=(now.minute // 10) * 10, second=0, microsecond=0),
        wave_height_ft=round(height, 1),
        dominant_period_s=round(period, 1),
        average_period_s=round(period * 0.6, 1),
        mean_wave_direction_deg=round(direction),
        swell_height_ft=round(height * 0.85, 1),
        swell_period_s=round(period, 1),
        swell_direction_deg=round(direction),
        wind_wave_height_ft=round(height * 0.35, 1),
        wind_wave_period_s=5.0,
        steepness="Average",
        wind_speed_mph=round(speed, 1),
        wind_gust_mph=round(speed * 1.3, 1),
        wind_direction_deg=wind_dir,
        water_temp_f=round(_water_temp_f(39.0, now), 1),
        air_temp_f=round(_air_temp_f(39.0, now), 1),
        pressure_hpa=1015.0,
        pressure_tendency_hpa=round(2.0 * math.sin(_hours_since_epoch(now) / 19), 1),
    )


def demo_forecast(lat: float, lon: float, days: int = 5) -> HourlySeries:
    now = datetime.now(PACIFIC).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(days=1)
    key = f"{lat:.3f},{lon:.3f}"

    times: list[datetime] = []
    values: dict[str, list[float | None]] = {
        name: []
        for name in (
            "wave_height", "wave_period", "wave_direction",
            "swell_wave_height", "swell_wave_period", "swell_wave_direction",
            "wind_wave_height", "sea_surface_temperature",
            "temperature_2m", "precipitation", "precipitation_probability",
            "cloud_cover", "visibility", "surface_pressure",
            "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
        )
    }

    for hour in range((days + 1) * 24):
        when = start + timedelta(hours=hour)
        height, period, direction = _swell_state(key, when)
        speed, wind_dir = _wind_state(key, when, lat, lon)

        times.append(when)
        values["wave_height"].append(round(height, 2))
        values["wave_period"].append(round(period, 1))
        values["wave_direction"].append(round(direction, 1))
        values["swell_wave_height"].append(round(height * 0.85, 2))
        values["swell_wave_period"].append(round(period, 1))
        values["swell_wave_direction"].append(round(direction, 1))
        values["wind_wave_height"].append(round(height * 0.35, 2))
        values["sea_surface_temperature"].append(round(_water_temp_f(lat, when), 1))
        values["temperature_2m"].append(round(_air_temp_f(lat, when), 1))

        # A wet spell every few days, seeded per location.
        rain_drive = math.sin(2 * math.pi * (_hours_since_epoch(when) + _seed("rain", key) * 90) / 130)
        precip = max(0.0, (rain_drive - 0.65) * 0.35)
        values["precipitation"].append(round(precip, 3))
        values["precipitation_probability"].append(round(max(0.0, rain_drive) * 90, 0))
        values["cloud_cover"].append(round(40 + 45 * rain_drive, 0))
        values["visibility"].append(9.0 if precip < 0.02 else 2.5)
        values["surface_pressure"].append(round(1015 - rain_drive * 9, 1))
        values["wind_speed_10m"].append(round(speed, 1))
        values["wind_direction_10m"].append(wind_dir)
        values["wind_gusts_10m"].append(round(speed * 1.35, 1))

    return HourlySeries(times=times, values=values, latitude=lat, longitude=lon)


def demo_river_reading(site_id: str) -> RiverReading:
    now = datetime.now(PACIFIC)
    day_of_year = now.timetuple().tm_yday
    # Winter high flow, summer baseflow.
    seasonal = 0.5 + 0.5 * math.cos(2 * math.pi * (day_of_year - 15) / 365)
    base = 300 + 9000 * seasonal ** 3
    return RiverReading(
        site_id=site_id,
        site_name=f"DEMO GAUGE {site_id}",
        discharge_cfs=round(base * (0.7 + 0.6 * _seed("river", site_id))),
        turbidity_fnu=None,
        observed_at=now,
    )
