"""NDBC buoy observations — the ground truth for what the ocean is doing now.

The National Data Buoy Center publishes a rolling plain-text file per station.
``{id}.txt`` carries the standard meteorological record; ``{id}.spec`` splits
the sea into swell and wind-wave components, which is what tells you whether
six feet of water is a long clean groundswell or a short vicious chop.

Both files are newest-record-first and use ``MM`` for missing data. Buoys go
down for maintenance, get hit by ships, and drop individual sensors while
reporting everything else, so every field here is optional by design.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone

from ..cache import CACHE
from ..http import UpstreamError, fetch_text

BASE_URL = "https://www.ndbc.noaa.gov/data/realtime2"
OBSERVATION_TTL_SECONDS = 600  # buoys report every 10 minutes

MISSING = "MM"

METERS_TO_FEET = 3.28084
MPS_TO_MPH = 2.236936

# The .spec file gives swell and wind-wave direction as compass points.
_COMPASS_DEGREES = {
    "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5,
    "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
    "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5,
    "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
}


def _num(token: str) -> float | None:
    if token is None or token == MISSING or token == "":
        return None
    try:
        return float(token)
    except ValueError:
        return None


def _direction(token: str) -> float | None:
    """Accept either degrees or a compass point, as the two files differ."""
    if token in (None, MISSING, ""):
        return None
    if token in _COMPASS_DEGREES:
        return _COMPASS_DEGREES[token]
    return _num(token)


@dataclass
class BuoyObservation:
    """One buoy record, normalised to imperial units."""

    station_id: str
    observed_at: datetime | None = None

    wave_height_ft: float | None = None
    dominant_period_s: float | None = None
    average_period_s: float | None = None
    mean_wave_direction_deg: float | None = None

    swell_height_ft: float | None = None
    swell_period_s: float | None = None
    swell_direction_deg: float | None = None
    wind_wave_height_ft: float | None = None
    wind_wave_period_s: float | None = None
    steepness: str | None = None

    wind_speed_mph: float | None = None
    wind_gust_mph: float | None = None
    wind_direction_deg: float | None = None

    water_temp_f: float | None = None
    air_temp_f: float | None = None
    pressure_hpa: float | None = None
    pressure_tendency_hpa: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["observed_at"] = self.observed_at.isoformat() if self.observed_at else None
        return d

    @property
    def has_waves(self) -> bool:
        return self.wave_height_ft is not None


def _parse_timestamp(fields: list[str]) -> datetime | None:
    try:
        year, month, day, hour, minute = (int(f) for f in fields[:5])
    except (ValueError, IndexError):
        return None
    try:
        return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
    except ValueError:
        return None


def _first_data_row(text: str, min_fields: int) -> list[str] | None:
    """NDBC files lead with two ``#`` header lines, then newest data first."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) >= min_fields:
            return fields
    return None


def parse_standard(station_id: str, text: str) -> BuoyObservation:
    """Parse the ``{id}.txt`` standard meteorological file.

    Columns: YY MM DD hh mm WDIR WSPD GST WVHT DPD APD MWD PRES ATMP WTMP
    DEWP VIS PTDY TIDE
    """
    obs = BuoyObservation(station_id=station_id)
    fields = _first_data_row(text, min_fields=15)
    if fields is None:
        raise UpstreamError(f"ndbc:{station_id}", "no data rows in station file")

    obs.observed_at = _parse_timestamp(fields)

    obs.wind_direction_deg = _direction(fields[5])
    wind_mps = _num(fields[6])
    gust_mps = _num(fields[7])
    obs.wind_speed_mph = wind_mps * MPS_TO_MPH if wind_mps is not None else None
    obs.wind_gust_mph = gust_mps * MPS_TO_MPH if gust_mps is not None else None

    wvht_m = _num(fields[8])
    obs.wave_height_ft = wvht_m * METERS_TO_FEET if wvht_m is not None else None
    obs.dominant_period_s = _num(fields[9])
    obs.average_period_s = _num(fields[10])
    obs.mean_wave_direction_deg = _direction(fields[11])

    obs.pressure_hpa = _num(fields[12])
    air_c = _num(fields[13])
    water_c = _num(fields[14])
    obs.air_temp_f = air_c * 9 / 5 + 32 if air_c is not None else None
    obs.water_temp_f = water_c * 9 / 5 + 32 if water_c is not None else None

    if len(fields) >= 18:
        obs.pressure_tendency_hpa = _num(fields[17])

    return obs


def parse_spectral(obs: BuoyObservation, text: str) -> BuoyObservation:
    """Merge the ``{id}.spec`` swell decomposition into an observation.

    Columns: YY MM DD hh mm WVHT SwH SwP WWH WWP SwD WWD STEEPNESS APD MWD
    """
    fields = _first_data_row(text, min_fields=13)
    if fields is None:
        return obs

    swell_m = _num(fields[6])
    wind_wave_m = _num(fields[8])
    obs.swell_height_ft = swell_m * METERS_TO_FEET if swell_m is not None else None
    obs.swell_period_s = _num(fields[7])
    obs.wind_wave_height_ft = (
        wind_wave_m * METERS_TO_FEET if wind_wave_m is not None else None
    )
    obs.wind_wave_period_s = _num(fields[9])
    obs.swell_direction_deg = _direction(fields[10])
    steepness = fields[12]
    obs.steepness = None if steepness == MISSING else steepness.title()
    return obs


async def _fetch_observation(station_id: str) -> BuoyObservation:
    text = await fetch_text(f"ndbc:{station_id}", f"{BASE_URL}/{station_id}.txt")
    obs = parse_standard(station_id, text)

    # The spectral file is a bonus, not a requirement — plenty of stations
    # never publish one, and a missing swell breakdown must not lose us the
    # wave height we already have.
    try:
        spec_text = await fetch_text(
            f"ndbc:{station_id}.spec", f"{BASE_URL}/{station_id}.spec", attempts=1
        )
        obs = parse_spectral(obs, spec_text)
    except Exception:
        pass

    return obs


async def get_observation(station_id: str) -> tuple[BuoyObservation, float]:
    """Latest observation for a buoy, with the age of the cached copy."""
    return await CACHE.get_or_fetch(
        f"ndbc:{station_id}",
        OBSERVATION_TTL_SECONDS,
        lambda: _fetch_observation(station_id),
    )
