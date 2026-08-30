"""Parsers for the four upstream data sources.

Every fixture here is in the real wire format of the service it stands for, so
these tests pin the parsing contract even though the tests themselves never
touch the network.
"""

from datetime import datetime, timezone

import pytest

from app.http import UpstreamError
from app.sources.ndbc import parse_spectral, parse_standard
from app.sources.noaa_tides import (
    PACIFIC,
    TideSeries,
    parse_curve,
    parse_hilo,
    parse_water_temp,
)
from app.sources.open_meteo import parse_hourly
from app.sources.usgs import parse_instantaneous


# --- NDBC --------------------------------------------------------------------


def test_ndbc_standard_file_converts_to_imperial(fixture_text):
    obs = parse_standard("46013", fixture_text("ndbc_46013.txt"))

    assert obs.observed_at == datetime(2026, 8, 30, 21, 10, tzinfo=timezone.utc)
    assert obs.wave_height_ft == pytest.approx(5.91, abs=0.01)   # 1.8 m
    assert obs.water_temp_f == pytest.approx(53.42, abs=0.01)    # 11.9 C
    assert obs.wind_speed_mph == pytest.approx(13.42, abs=0.01)  # 6.0 m/s
    assert obs.dominant_period_s == 12.0
    assert obs.pressure_tendency_hpa == -1.2


def test_ndbc_takes_the_newest_row_not_the_last(fixture_text):
    """NDBC files are newest-first; reading the last line would be hours stale."""
    obs = parse_standard("46013", fixture_text("ndbc_46013.txt"))
    assert obs.observed_at.hour == 21 and obs.observed_at.minute == 10


def test_ndbc_spectral_file_adds_the_swell_breakdown(fixture_text):
    obs = parse_standard("46013", fixture_text("ndbc_46013.txt"))
    obs = parse_spectral(obs, fixture_text("ndbc_46013.spec"))

    assert obs.swell_period_s == 13.3
    assert obs.swell_direction_deg == 292.5  # "WNW" as a compass point
    assert obs.swell_height_ft == pytest.approx(5.25, abs=0.01)
    assert obs.steepness == "Average"


def test_ndbc_missing_sensors_become_none_not_zero(fixture_text):
    """A buoy that loses its wave sensor still reports wind. Scoring a missing
    wave height as zero would read as flat calm, which is the dangerous
    direction to be wrong in."""
    obs = parse_standard("46999", fixture_text("ndbc_sensor_outage.txt"))

    assert obs.wave_height_ft is None
    assert obs.water_temp_f is None
    assert obs.has_waves is False
    assert obs.wind_speed_mph == pytest.approx(20.13, abs=0.01)


def test_ndbc_empty_file_raises():
    with pytest.raises(UpstreamError):
        parse_standard("46013", "#YY MM DD hh mm\n#yr mo dy hr mn\n")


# --- NOAA CO-OPS -------------------------------------------------------------


def test_coops_hilo_parses_events_in_station_local_time(fixture_json):
    events = parse_hilo("9415020", fixture_json("coops_hilo.json"))

    assert len(events) == 6
    assert events[0].kind == "H"
    assert events[0].height_ft == pytest.approx(5.412)
    assert events[0].time == datetime(2026, 8, 30, 2, 41, tzinfo=PACIFIC)


def test_coops_error_payload_raises_with_the_upstream_message(fixture_json):
    with pytest.raises(UpstreamError, match="No Predictions data"):
        parse_hilo("9415020", fixture_json("coops_error.json"))


def test_coops_water_temperature(fixture_json):
    assert parse_water_temp("9415020", fixture_json("coops_wtemp.json")) == 53.8


def test_coops_water_temperature_missing_returns_none():
    assert parse_water_temp("9415020", {"data": []}) is None


def test_tide_series_interpolates_exactly_at_the_turns(fixture_json):
    events = parse_hilo("x", fixture_json("coops_hilo.json"))
    series = TideSeries("x", events, [])

    for event in events[1:-1]:
        assert series.height_at(event.time) == pytest.approx(event.height_ft, abs=0.01)


def test_tide_state_direction_and_rate(fixture_json):
    events = parse_hilo("x", fixture_json("coops_hilo.json"))
    series = TideSeries("x", events, [])

    # Mid-ebb between the 02:41 high and the 09:12 low.
    ebbing = series.state_at(datetime(2026, 8, 30, 6, 0, tzinfo=PACIFIC))
    assert ebbing.direction == "ebbing"
    assert ebbing.rate_ft_per_hr < -0.5

    # Mid-flood between the 09:12 low and the 15:38 high.
    flooding = series.state_at(datetime(2026, 8, 30, 12, 0, tzinfo=PACIFIC))
    assert flooding.direction == "flooding"
    assert flooding.rate_ft_per_hr > 0.5

    # Slack at the turn itself.
    slack = series.state_at(datetime(2026, 8, 30, 9, 12, tzinfo=PACIFIC))
    assert slack.direction == "slack"


def test_tide_state_reports_the_cycle_exchange(fixture_json):
    events = parse_hilo("x", fixture_json("coops_hilo.json"))
    series = TideSeries("x", events, [])
    state = series.state_at(datetime(2026, 8, 30, 6, 0, tzinfo=PACIFIC))
    # 5.412 ft high down to a 0.213 ft low.
    assert state.cycle_range_ft == pytest.approx(5.199, abs=0.01)


def test_tide_curve_is_preferred_over_interpolation(fixture_json):
    """When the hourly curve is present it wins, because it is the real
    harmonic prediction rather than our cosine approximation."""
    events = parse_hilo("x", fixture_json("coops_hilo.json"))
    curve = parse_curve(
        "x",
        {
            "predictions": [
                {"t": "2026-08-30 06:00", "v": "9.99"},
                {"t": "2026-08-30 07:00", "v": "9.99"},
            ]
        },
    )
    series = TideSeries("x", events, curve)
    assert series.height_at(datetime(2026, 8, 30, 6, 30, tzinfo=PACIFIC)) == pytest.approx(9.99)


# --- Open-Meteo --------------------------------------------------------------


def test_open_meteo_converts_metres_and_celsius():
    payload = {
        "hourly_units": {"wave_height": "m", "sea_surface_temperature": "°C"},
        "hourly": {
            "time": ["2026-08-30T18:00", "2026-08-30T19:00"],
            "wave_height": [1.5, 3.0],
            "sea_surface_temperature": [12.0, 13.0],
        },
    }
    series = parse_hourly("t", payload)
    assert series.values["wave_height"][0] == pytest.approx(4.92, abs=0.01)
    assert series.values["sea_surface_temperature"][0] == pytest.approx(53.6, abs=0.1)


def test_open_meteo_leaves_already_imperial_values_alone():
    payload = {
        "hourly_units": {"wave_height": "ft", "wind_speed_10m": "mp/h"},
        "hourly": {
            "time": ["2026-08-30T18:00"],
            "wave_height": [6.0],
            "wind_speed_10m": [12.0],
        },
    }
    series = parse_hourly("t", payload)
    assert series.values["wave_height"][0] == 6.0
    assert series.values["wind_speed_10m"][0] == 12.0


def test_open_meteo_visibility_becomes_miles():
    payload = {
        "hourly_units": {"visibility": "m"},
        "hourly": {"time": ["2026-08-30T18:00"], "visibility": [1609.344]},
    }
    series = parse_hourly("t", payload)
    assert series.values["visibility"][0] == pytest.approx(1.0, abs=0.001)


def test_open_meteo_preserves_nulls():
    payload = {
        "hourly_units": {"wave_height": "m"},
        "hourly": {"time": ["2026-08-30T18:00"], "wave_height": [None]},
    }
    assert parse_hourly("t", payload).values["wave_height"] == [None]


def test_open_meteo_missing_hourly_block_raises():
    with pytest.raises(UpstreamError):
        parse_hourly("t", {"latitude": 38.0})


def test_open_meteo_lookup_outside_the_window_returns_empty():
    payload = {
        "hourly_units": {"wave_height": "ft"},
        "hourly": {"time": ["2026-08-30T18:00"], "wave_height": [4.0]},
    }
    series = parse_hourly("t", payload)
    assert series.at(datetime(2026, 8, 30, 18, 0, tzinfo=PACIFIC)) == {"wave_height": 4.0}
    assert series.at(datetime(2026, 9, 5, 18, 0, tzinfo=PACIFIC)) == {}


def test_open_meteo_merge_joins_weather_onto_the_marine_time_base():
    marine = parse_hourly("m", {
        "hourly_units": {"wave_height": "ft"},
        "hourly": {"time": ["2026-08-30T18:00", "2026-08-30T19:00"], "wave_height": [4.0, 5.0]},
    })
    weather = parse_hourly("w", {
        "hourly_units": {"temperature_2m": "°F"},
        "hourly": {"time": ["2026-08-30T18:00", "2026-08-30T19:00"], "temperature_2m": [60.0, 58.0]},
    })
    merged = marine.merge(weather)
    assert merged.values["wave_height"] == [4.0, 5.0]
    assert merged.values["temperature_2m"] == [60.0, 58.0]


# --- USGS --------------------------------------------------------------------


def test_usgs_takes_the_latest_discharge_reading(fixture_json):
    reading = parse_instantaneous("11477000", fixture_json("usgs_eel.json"))
    assert reading.discharge_cfs == 1230.0
    assert reading.site_name == "EEL R A SCOTIA CA"


def test_usgs_drops_the_no_data_sentinel(fixture_json):
    """USGS reports missing values as -999999 rather than omitting them."""
    reading = parse_instantaneous("11477000", fixture_json("usgs_eel.json"))
    assert reading.turbidity_fnu is None


def test_usgs_empty_response_raises():
    with pytest.raises(UpstreamError):
        parse_instantaneous("11477000", {"value": {"timeSeries": []}})
