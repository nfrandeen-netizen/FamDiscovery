"""Open-Meteo marine and weather forecasts.

A buoy tells you what the ocean is doing right now; it cannot tell you whether
Saturday evening is worth the drive. Open-Meteo serves gridded hourly marine
and weather forecasts for any point, free and without an API key, which is
what lets this app rank fishing windows days ahead.

Open-Meteo honours unit hints but is documented to fall back to defaults for
some variables, so rather than trusting the request we read the ``hourly_units``
block that comes back and normalise from whatever it actually sent.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..cache import CACHE
from ..http import UpstreamError, fetch_json

MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PACIFIC = ZoneInfo("America/Los_Angeles")

FORECAST_TTL_SECONDS = 1800  # the models update hourly at best

MARINE_VARIABLES = (
    "wave_height",
    "wave_period",
    "wave_direction",
    "swell_wave_height",
    "swell_wave_period",
    "swell_wave_direction",
    "wind_wave_height",
    "wind_wave_period",
    "sea_surface_temperature",
)

WEATHER_VARIABLES = (
    "temperature_2m",
    "apparent_temperature",
    "precipitation",
    "precipitation_probability",
    "weather_code",
    "cloud_cover",
    "visibility",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
)

# Everything downstream of this module works in feet, mph, Fahrenheit and
# statute miles. Each entry maps an Open-Meteo unit string to a converter.
_UNIT_CONVERSIONS = {
    "m": lambda v: v * 3.28084,          # metres -> feet
    "ft": lambda v: v,
    "°C": lambda v: v * 9 / 5 + 32,      # Celsius -> Fahrenheit
    "°F": lambda v: v,
    "km/h": lambda v: v * 0.621371,      # -> mph
    "m/s": lambda v: v * 2.236936,
    "kn": lambda v: v * 1.15078,
    "mp/h": lambda v: v,
    "mph": lambda v: v,
    "mm": lambda v: v / 25.4,            # -> inches
    "inch": lambda v: v,
}

# Variables whose units we care about; anything else passes through untouched
# (degrees, percentages, WMO weather codes, hPa).
_CONVERTIBLE = {
    "wave_height", "swell_wave_height", "wind_wave_height",
    "sea_surface_temperature", "temperature_2m", "apparent_temperature",
    "precipitation", "wind_speed_10m", "wind_gusts_10m",
}


@dataclass
class HourlySeries:
    """Hourly forecast values, normalised to imperial units."""

    times: list[datetime]
    values: dict[str, list[float | None]]
    latitude: float | None = None
    longitude: float | None = None

    def __post_init__(self) -> None:
        self._index = list(self.times)

    def at(self, when: datetime, max_gap_hours: float = 1.5) -> dict[str, float | None]:
        """Values for the hour nearest ``when``.

        Returns an empty dict when the requested time falls outside the
        forecast window, so callers can tell "no data" from "zero".
        """
        if not self.times:
            return {}
        idx = bisect.bisect_left(self._index, when)
        candidates = [i for i in (idx - 1, idx) if 0 <= i < len(self.times)]
        if not candidates:
            return {}
        best = min(candidates, key=lambda i: abs((self.times[i] - when).total_seconds()))
        if abs((self.times[best] - when).total_seconds()) > max_gap_hours * 3600:
            return {}
        return {name: series[best] for name, series in self.values.items()}

    def merge(self, other: "HourlySeries") -> "HourlySeries":
        """Combine marine and weather series onto this series' time base."""
        merged = dict(self.values)
        for name in other.values:
            merged[name] = []
        for when in self.times:
            row = other.at(when)
            for name in other.values:
                merged[name].append(row.get(name))
        return HourlySeries(
            times=list(self.times),
            values=merged,
            latitude=self.latitude if self.latitude is not None else other.latitude,
            longitude=self.longitude if self.longitude is not None else other.longitude,
        )

    @property
    def covered_hours(self) -> int:
        return len(self.times)


def _parse_time(stamp: str) -> datetime:
    # Open-Meteo emits local ISO stamps without an offset when timezone= is set.
    dt = datetime.fromisoformat(stamp)
    return dt.replace(tzinfo=PACIFIC) if dt.tzinfo is None else dt


def parse_hourly(source: str, payload: dict) -> HourlySeries:
    if "error" in payload and payload.get("error"):
        raise UpstreamError(source, str(payload.get("reason", "request rejected")))

    hourly = payload.get("hourly")
    if not hourly or "time" not in hourly:
        raise UpstreamError(source, "response contained no hourly block")

    units = payload.get("hourly_units", {}) or {}
    times = [_parse_time(t) for t in hourly["time"]]

    values: dict[str, list[float | None]] = {}
    for name, series in hourly.items():
        if name == "time":
            continue
        convert = None
        if name in _CONVERTIBLE:
            convert = _UNIT_CONVERSIONS.get(units.get(name, ""))
        converted: list[float | None] = []
        for raw in series:
            if raw is None:
                converted.append(None)
            else:
                converted.append(convert(raw) if convert else float(raw))
        values[name] = converted

    # Visibility arrives in metres by default; the rest of the app wants miles.
    if "visibility" in values and units.get("visibility", "m") == "m":
        values["visibility"] = [
            None if v is None else v / 1609.344 for v in values["visibility"]
        ]

    return HourlySeries(
        times=times,
        values=values,
        latitude=payload.get("latitude"),
        longitude=payload.get("longitude"),
    )


async def _fetch_marine(lat: float, lon: float, days: int) -> HourlySeries:
    payload = await fetch_json(
        "open-meteo:marine",
        MARINE_URL,
        params={
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "hourly": ",".join(MARINE_VARIABLES),
            "length_unit": "imperial",
            "temperature_unit": "fahrenheit",
            "timezone": "America/Los_Angeles",
            "forecast_days": days,
            "past_days": 1,
        },
    )
    return parse_hourly("open-meteo:marine", payload)


async def _fetch_weather(lat: float, lon: float, days: int) -> HourlySeries:
    payload = await fetch_json(
        "open-meteo:weather",
        FORECAST_URL,
        params={
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "hourly": ",".join(WEATHER_VARIABLES),
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "America/Los_Angeles",
            "forecast_days": days,
            "past_days": 1,
        },
    )
    return parse_hourly("open-meteo:weather", payload)


async def get_forecast(lat: float, lon: float, days: int = 5) -> tuple[HourlySeries, float]:
    """Merged marine + weather hourly forecast for a point.

    The marine grid is the spine because surf is the factor that decides
    whether you go at all; weather is joined onto its hours.
    """

    async def build() -> HourlySeries:
        marine = await _fetch_marine(lat, lon, days)
        try:
            weather = await _fetch_weather(lat, lon, days)
        except Exception:
            # Losing the weather model costs us comfort scoring, not the trip.
            return marine
        return marine.merge(weather)

    key = f"open-meteo:{round(lat, 3)}:{round(lon, 3)}:{days}"
    return await CACHE.get_or_fetch(key, FORECAST_TTL_SECONDS, build)
