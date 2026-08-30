"""Sun and moon maths, checked against known events."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.astronomy import (
    is_dark,
    light_phase,
    moon_info,
    sun_altitude,
    sun_times,
    to_julian,
)

BODEGA = (38.303, -123.065)
PDT = timezone(timedelta(hours=-7))
PST = timezone(timedelta(hours=-8))


def test_julian_day_of_j2000_epoch():
    j2000 = datetime(2000, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert to_julian(j2000) == pytest.approx(2451545.0, abs=1e-6)


def test_julian_requires_timezone():
    with pytest.raises(ValueError):
        to_julian(datetime(2026, 1, 1, 12, 0))


def test_summer_solstice_sunrise_and_sunset_at_bodega():
    """Published times for Bodega Bay on the 2026 solstice are 05:48 and 20:39 PDT."""
    times = sun_times(date(2026, 6, 21), *BODEGA)
    assert times.sunrise.astimezone(PDT).strftime("%H:%M") == "05:48"
    assert times.sunset.astimezone(PDT).strftime("%H:%M") == "20:39"


def test_winter_solstice_is_much_shorter():
    summer = sun_times(date(2026, 6, 21), *BODEGA)
    winter = sun_times(date(2026, 12, 21), *BODEGA)

    summer_length = (summer.sunset - summer.sunrise).total_seconds() / 3600
    winter_length = (winter.sunset - winter.sunrise).total_seconds() / 3600

    assert summer_length == pytest.approx(14.85, abs=0.15)
    assert winter_length == pytest.approx(9.5, abs=0.15)


def test_civil_twilight_brackets_sunrise_and_sunset():
    times = sun_times(date(2026, 9, 15), *BODEGA)
    assert times.dawn < times.sunrise
    assert times.dusk > times.sunset
    # Civil twilight at this latitude runs roughly half an hour.
    assert 20 < (times.sunrise - times.dawn).total_seconds() / 60 < 45


def test_known_full_moon_is_fully_lit():
    full = datetime(2026, 1, 3, 10, 0, tzinfo=timezone.utc)
    info = moon_info(full)
    assert info.illumination > 0.98
    assert info.phase_name == "Full moon"


def test_known_new_moon_is_dark():
    new = datetime(2026, 1, 18, 19, 52, tzinfo=timezone.utc)
    info = moon_info(new)
    assert info.illumination < 0.02
    assert info.phase_name == "New moon"


def test_moon_age_stays_within_the_synodic_month():
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    for hours in range(0, 24 * 40, 7):
        info = moon_info(start + timedelta(hours=hours))
        assert 0 <= info.age_days < 29.6
        assert 0.0 <= info.illumination <= 1.0


def test_sun_is_high_at_local_noon_and_below_horizon_at_midnight():
    noon = datetime(2026, 6, 21, 20, 10, tzinfo=timezone.utc)  # ~13:10 PDT
    midnight = datetime(2026, 6, 21, 8, 0, tzinfo=timezone.utc)  # ~01:00 PDT
    assert sun_altitude(noon, *BODEGA) > 60
    assert sun_altitude(midnight, *BODEGA) < -10


def test_light_phase_transitions_through_a_day():
    day = datetime(2026, 9, 15, 20, 0, tzinfo=timezone.utc)  # 13:00 PDT
    night = datetime(2026, 9, 16, 8, 0, tzinfo=timezone.utc)  # 01:00 PDT
    assert light_phase(day, *BODEGA) == "day"
    assert light_phase(night, *BODEGA) == "night"
    assert is_dark(night, *BODEGA)
    assert not is_dark(day, *BODEGA)
