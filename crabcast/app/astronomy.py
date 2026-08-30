"""Sun and moon maths, computed locally.

Crab move shallow after dark, so light level is a real scoring factor and we
want it available without a network round trip. These are the standard
low-precision solar/lunar approximations: sunrise and sunset land within a
couple of minutes of the published tables, which is far finer than anything
the rest of the model cares about.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

# Sun altitude at "sunrise": the disc's upper limb on the horizon, refracted.
SUNRISE_ALTITUDE_DEG = -0.833
# Civil twilight: usable light without the sun up. The prime snaring window
# straddles this line at both ends of the day.
CIVIL_TWILIGHT_ALTITUDE_DEG = -6.0

SYNODIC_MONTH_DAYS = 29.530588853
# A reference new moon: 2000-01-06 18:14 UTC.
_REFERENCE_NEW_MOON_JD = 2451550.26

_UNIX_EPOCH_JD = 2440587.5


def to_julian(dt: datetime) -> float:
    """Julian day number for an aware datetime."""
    if dt.tzinfo is None:
        raise ValueError("to_julian requires a timezone-aware datetime")
    return dt.astimezone(timezone.utc).timestamp() / 86400.0 + _UNIX_EPOCH_JD


def from_julian(jd: float) -> datetime:
    """Inverse of :func:`to_julian`, returning UTC."""
    return datetime.fromtimestamp((jd - _UNIX_EPOCH_JD) * 86400.0, tz=timezone.utc)


@dataclass(frozen=True)
class SunTimes:
    """Sun events for one local day. Any field may be None above the Arctic
    circle or in polar night; on this coast they are always populated."""

    sunrise: datetime | None
    sunset: datetime | None
    dawn: datetime | None  # start of civil twilight
    dusk: datetime | None  # end of civil twilight
    solar_noon: datetime


def _solar_event_times(day: date, lat: float, lon: float, altitude_deg: float):
    """Return (rise, set, transit) in UTC for a given sun altitude.

    Implements the standard sunrise equation. Returns (None, None, transit)
    when the sun never reaches the requested altitude that day.
    """
    # Julian day at local midnight-ish for this calendar date.
    jd = to_julian(datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc))
    n = round(jd - 2451545.0 + 0.0008)

    # Mean solar time at this longitude.
    mean_solar_time = n - lon / 360.0

    # Solar mean anomaly.
    m = math.radians((357.5291 + 0.98560028 * mean_solar_time) % 360.0)
    # Equation of the centre.
    c = 1.9148 * math.sin(m) + 0.0200 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    # Ecliptic longitude.
    lam = math.radians((math.degrees(m) + c + 180.0 + 102.9372) % 360.0)

    transit = 2451545.0 + mean_solar_time + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)

    # Declination of the sun.
    sin_dec = math.sin(lam) * math.sin(math.radians(23.44))
    dec = math.asin(sin_dec)

    phi = math.radians(lat)
    cos_omega = (
        math.sin(math.radians(altitude_deg)) - math.sin(phi) * sin_dec
    ) / (math.cos(phi) * math.cos(dec))

    if cos_omega > 1 or cos_omega < -1:
        # Sun stays entirely below or above the requested altitude all day.
        return None, None, from_julian(transit)

    omega = math.degrees(math.acos(cos_omega))
    rise = transit - omega / 360.0
    sset = transit + omega / 360.0
    return from_julian(rise), from_julian(sset), from_julian(transit)


def sun_times(day: date, lat: float, lon: float) -> SunTimes:
    """Sunrise, sunset and civil twilight for a date at a location."""
    rise, sset, transit = _solar_event_times(day, lat, lon, SUNRISE_ALTITUDE_DEG)
    dawn, dusk, _ = _solar_event_times(day, lat, lon, CIVIL_TWILIGHT_ALTITUDE_DEG)
    return SunTimes(sunrise=rise, sunset=sset, dawn=dawn, dusk=dusk, solar_noon=transit)


def sun_altitude(when: datetime, lat: float, lon: float) -> float:
    """Sun altitude above the horizon, in degrees, at an instant."""
    jd = to_julian(when)
    d = jd - 2451545.0

    mean_anomaly = math.radians((357.5291 + 0.98560028 * d) % 360.0)
    c = (
        1.9148 * math.sin(mean_anomaly)
        + 0.0200 * math.sin(2 * mean_anomaly)
        + 0.0003 * math.sin(3 * mean_anomaly)
    )
    ecliptic_lon = math.radians(
        (math.degrees(mean_anomaly) + c + 180.0 + 102.9372) % 360.0
    )

    dec = math.asin(math.sin(ecliptic_lon) * math.sin(math.radians(23.44)))
    right_ascension = math.atan2(
        math.sin(ecliptic_lon) * math.cos(math.radians(23.44)), math.cos(ecliptic_lon)
    )

    # Greenwich mean sidereal time, then local hour angle.
    gmst = math.radians((280.16 + 360.9856235 * d) % 360.0)
    hour_angle = gmst + math.radians(lon) - right_ascension

    phi = math.radians(lat)
    altitude = math.asin(
        math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(hour_angle)
    )
    return math.degrees(altitude)


@dataclass(frozen=True)
class MoonInfo:
    age_days: float
    illumination: float  # 0.0 new .. 1.0 full
    phase_name: str


_PHASE_NAMES = (
    (1.85, "New moon"),
    (5.54, "Waxing crescent"),
    (9.23, "First quarter"),
    (12.92, "Waxing gibbous"),
    (16.61, "Full moon"),
    (20.31, "Waning gibbous"),
    (24.00, "Last quarter"),
    (27.69, "Waning crescent"),
)


def moon_info(when: datetime) -> MoonInfo:
    """Moon age, illuminated fraction and phase name at an instant."""
    age = (to_julian(when) - _REFERENCE_NEW_MOON_JD) % SYNODIC_MONTH_DAYS
    illumination = (1.0 - math.cos(2.0 * math.pi * age / SYNODIC_MONTH_DAYS)) / 2.0
    name = "New moon"
    for boundary, label in _PHASE_NAMES:
        if age < boundary:
            name = label
            break
    return MoonInfo(age_days=age, illumination=illumination, phase_name=name)


def is_dark(when: datetime, lat: float, lon: float) -> bool:
    """True once the sun is below civil twilight — full darkness for fishing."""
    return sun_altitude(when, lat, lon) < CIVIL_TWILIGHT_ALTITUDE_DEG


def light_phase(when: datetime, lat: float, lon: float) -> str:
    """Coarse light bucket used by the scoring engine and the UI."""
    alt = sun_altitude(when, lat, lon)
    if alt >= 10.0:
        return "day"
    if alt >= SUNRISE_ALTITUDE_DEG:
        return "low_sun"
    if alt >= CIVIL_TWILIGHT_ALTITUDE_DEG:
        return "twilight"
    return "night"
