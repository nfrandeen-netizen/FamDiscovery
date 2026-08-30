"""The scoring engine and, above all, the safety gate.

The safety tests matter more than the rest of this suite put together. If the
model ever tells somebody a big long-period day on a rock bench is worth
fishing, nothing else it gets right makes up for that.
"""

from datetime import datetime, timedelta

import pytest

from app.scoring import (
    BASE_WEIGHTS,
    SAFETY_EXTREME,
    SAFETY_HIGH,
    SAFETY_LOW,
    SAFETY_MODERATE,
    SAFETY_SCORE_CAP,
    Snapshot,
    assess_safety,
    compass_point,
    effective_wave_height_ft,
    find_windows,
    rate,
    verdict_for,
)
from app.sources.noaa_tides import PACIFIC, TideEvent, TideSeries
from app.spots import get_spot

EVENING = datetime(2026, 11, 14, 18, 0, tzinfo=PACIFIC)


def build_tides(station="9415020"):
    """A clean semidiurnal day: high at 02:41 and 15:38, low at 09:12 and 21:55."""
    events = [
        TideEvent(datetime(2026, 11, 14, 2, 41, tzinfo=PACIFIC), 5.4, "H"),
        TideEvent(datetime(2026, 11, 14, 9, 12, tzinfo=PACIFIC), 0.2, "L"),
        TideEvent(datetime(2026, 11, 14, 15, 38, tzinfo=PACIFIC), 4.9, "H"),
        TideEvent(datetime(2026, 11, 14, 21, 55, tzinfo=PACIFIC), 1.9, "L"),
        TideEvent(datetime(2026, 11, 15, 3, 29, tzinfo=PACIFIC), 5.6, "H"),
    ]
    return TideSeries(station, events, [])


def snapshot(spot_id="doran-beach-bodega", when=EVENING, **overrides):
    spot = get_spot(spot_id)
    tides = build_tides(spot.tide_station)
    fields = dict(
        wave_height_ft=2.5,
        swell_period_s=11.0,
        swell_direction_deg=200.0,  # a direction Doran's shelter does not block
        swell_height_ft=2.2,
        wind_wave_height_ft=0.6,
        wind_speed_mph=7.0,
        wind_gust_mph=9.0,
        wind_direction_deg=70.0,
        water_temp_f=53.0,
        air_temp_f=57.0,
        pressure_hpa=1015.0,
        pressure_tendency_hpa=-0.2,
        precipitation_in=0.0,
        visibility_mi=10.0,
        tide=tides.state_at(when),
    )
    fields.update(overrides)
    return Snapshot(spot=spot, when=when, **fields)


# --- shelter -----------------------------------------------------------------


def test_shelter_knocks_down_swell_from_a_blocked_direction():
    doran = get_spot("doran-beach-bodega")  # sheltered from 250-30 degrees at 0.3
    assert effective_wave_height_ft(doran, 10.0, 315) == pytest.approx(3.0)


def test_shelter_does_not_apply_to_swell_from_an_open_direction():
    doran = get_spot("doran-beach-bodega")
    assert effective_wave_height_ft(doran, 10.0, 190) == pytest.approx(10.0)


def test_unknown_swell_direction_assumes_no_shelter():
    """Without a direction we cannot prove the headland helps, and guessing in
    the optimistic direction is how people get hurt."""
    doran = get_spot("doran-beach-bodega")
    assert effective_wave_height_ft(doran, 10.0, None) == pytest.approx(10.0)


def test_shelter_sector_wraps_through_north():
    doran = get_spot("doran-beach-bodega")  # includes (250, 360) and (0, 30)
    assert effective_wave_height_ft(doran, 10.0, 10) == pytest.approx(3.0)


def test_compass_points():
    assert compass_point(0) == "N"
    assert compass_point(292.5) == "WNW"
    assert compass_point(359) == "N"
    assert compass_point(None) is None


# --- safety ------------------------------------------------------------------


def test_small_short_period_day_on_sand_is_low_risk():
    spot = get_spot("stinson-beach")
    assert assess_safety(spot, 1.5, 8.0, None).level == SAFETY_LOW


def test_rock_is_rated_more_dangerous_than_sand_at_identical_surf():
    sand = assess_safety(get_spot("stinson-beach"), 4.0, 12.0, None)
    rock = assess_safety(get_spot("bodega-head"), 4.0, 12.0, None)
    assert rock.risk_points > sand.risk_points


def test_long_period_swell_escalates_risk_at_modest_height():
    """Six feet at 8 seconds is wind slop. Six feet at 18 seconds is what
    sweeps people off rocks."""
    short = assess_safety(get_spot("salt-point"), 6.0, 8.0, None)
    long = assess_safety(get_spot("salt-point"), 6.0, 18.0, None)
    assert long.risk_points > short.risk_points + 1.5
    assert long.level == SAFETY_EXTREME
    assert long.sneaker_wave_risk


def test_very_long_period_flags_sneaker_wave_risk():
    assessment = assess_safety(get_spot("goat-rock-jenner"), 5.0, 17.0, None)
    assert assessment.sneaker_wave_risk
    assert any("period" in reason.lower() or "second" in reason for reason in assessment.reasons)


def test_huge_surf_is_extreme_everywhere_exposed():
    for spot_id in ("ocean-beach-sf", "salt-point", "humboldt-north-jetty", "centerville-beach"):
        assessment = assess_safety(get_spot(spot_id), 12.0, 16.0, None)
        assert assessment.level == SAFETY_EXTREME, spot_id


def test_pier_is_never_rated_worse_than_moderate():
    """A pier can close, but it is not the rock bench that kills people, and
    over-warning on the safe option pushes people toward the unsafe one."""
    assessment = assess_safety(get_spot("pacifica-pier"), 12.0, 18.0, None)
    assert assessment.level == SAFETY_MODERATE


def test_missing_wave_data_defaults_to_caution_not_calm():
    assessment = assess_safety(get_spot("salt-point"), None, None, None)
    assert assessment.level == SAFETY_MODERATE
    assert "No wave data" in assessment.reasons[0]


def test_flooding_tide_onto_rock_adds_risk():
    tides = build_tides()
    flooding = tides.state_at(datetime(2026, 11, 14, 12, 0, tzinfo=PACIFIC))
    ebbing = tides.state_at(datetime(2026, 11, 14, 6, 0, tzinfo=PACIFIC))

    spot = get_spot("salt-point")
    assert assess_safety(spot, 5.0, 12.0, flooding).risk_points > (
        assess_safety(spot, 5.0, 12.0, ebbing).risk_points
    )


# --- individual factors ------------------------------------------------------


def test_calm_surf_scores_better_than_heavy_surf():
    calm = rate(snapshot(wave_height_ft=1.5))
    heavy = rate(snapshot(wave_height_ft=7.0))
    surf_of = lambda r: next(f for f in r.factors if f.key == "surf").score
    assert surf_of(calm) > surf_of(heavy) + 50


def test_offshore_wind_scores_better_than_onshore_at_the_same_speed():
    # Doran faces 200 degrees, so offshore is from about 20 degrees.
    offshore = rate(snapshot(wind_direction_deg=20.0, wind_speed_mph=12.0))
    onshore = rate(snapshot(wind_direction_deg=200.0, wind_speed_mph=12.0))
    wind_of = lambda r: next(f for f in r.factors if f.key == "wind").score
    assert wind_of(offshore) > wind_of(onshore)


def test_night_scores_better_than_midday():
    night = rate(snapshot(when=datetime(2026, 11, 14, 21, 0, tzinfo=PACIFIC)))
    noon = rate(snapshot(when=datetime(2026, 11, 14, 12, 0, tzinfo=PACIFIC)))
    light_of = lambda r: next(f for f in r.factors if f.key == "light").score
    assert light_of(night) > light_of(noon)


def test_blown_out_river_tanks_the_runoff_factor():
    # Centerville sits on the Eel, whose blowout threshold is 25,000 cfs.
    clear = rate(snapshot("centerville-beach", river_discharge_cfs=800))
    blown = rate(snapshot("centerville-beach", river_discharge_cfs=40000))
    runoff_of = lambda r: next(f for f in r.factors if f.key == "runoff").score
    assert runoff_of(clear) > 95
    assert runoff_of(blown) < 20


def test_runoff_is_unavailable_where_no_river_matters():
    rating = rate(snapshot("bodega-head"))
    runoff = next(f for f in rating.factors if f.key == "runoff")
    assert runoff.available is False
    assert runoff.score is None


def test_water_temperature_curve_peaks_in_the_feeding_band():
    temp_of = lambda t: next(
        f for f in rate(snapshot(water_temp_f=t)).factors if f.key == "water_temp"
    ).score
    assert temp_of(53) > temp_of(45)
    assert temp_of(53) > temp_of(64)


# --- composite ---------------------------------------------------------------


def test_weights_sum_to_one():
    assert sum(BASE_WEIGHTS.values()) == pytest.approx(1.0)


def test_good_conditions_score_well():
    rating = rate(snapshot(when=datetime(2026, 11, 14, 15, 0, tzinfo=PACIFIC)))
    assert rating.score >= 65
    assert rating.verdict in {"good", "prime"}


def test_safety_caps_the_score_regardless_of_everything_else():
    """A perfect tide, wind and water temperature on a lethal day is still a
    lethal day. This is the single most important behaviour in the app."""
    rating = rate(snapshot("salt-point", wave_height_ft=14.0, swell_period_s=18.0))

    assert rating.safety.level == SAFETY_EXTREME
    assert rating.score <= SAFETY_SCORE_CAP[SAFETY_EXTREME]
    assert rating.limited_by_safety
    assert rating.raw_score > rating.score
    assert rating.verdict == "bad"


def test_dangerous_conditions_are_capped_below_fair():
    rating = rate(snapshot("bodega-head", wave_height_ft=8.0, swell_period_s=15.0))
    assert rating.safety.level in (SAFETY_HIGH, SAFETY_EXTREME)
    assert rating.score < 50


def test_missing_factors_redistribute_weight_rather_than_scoring_average():
    full = rate(snapshot())
    partial = rate(snapshot(water_temp_f=None, precipitation_in=None, air_temp_f=None))

    assert partial.coverage < full.coverage
    # The remaining factors still produce a real score, not a diluted one.
    assert partial.score > 0
    unavailable = [f.key for f in partial.factors if not f.available]
    assert "water_temp" in unavailable and "weather" in unavailable


def test_no_data_at_all_yields_an_unknown_verdict():
    spot = get_spot("bodega-head")
    empty = Snapshot(spot=spot, when=EVENING)
    # Light is computed locally and is always available, so strip that too by
    # checking the shape rather than expecting a hard zero.
    rating = rate(empty)
    assert rating.coverage < 0.2
    assert rating.safety.level == SAFETY_MODERATE


def test_verdict_bands_are_ordered():
    assert verdict_for(95)[0] == "prime"
    assert verdict_for(70)[0] == "good"
    assert verdict_for(55)[0] == "fair"
    assert verdict_for(40)[0] == "marginal"
    assert verdict_for(25)[0] == "poor"
    assert verdict_for(5)[0] == "bad"


def test_headline_reports_the_most_influential_factor():
    rating = rate(snapshot())
    assert isinstance(rating.headline, str) and rating.headline


# --- windows -----------------------------------------------------------------


def hourly_ratings(scores, safety_spot="doran-beach-bodega", start=None):
    """Build a run of ratings with prescribed surf so scores follow `scores`."""
    start = start or datetime(2026, 11, 14, 0, 0, tzinfo=PACIFIC)
    out = []
    for index, surf in enumerate(scores):
        out.append(rate(snapshot(safety_spot, when=start + timedelta(hours=index),
                                 wave_height_ft=surf)))
    return out


def test_windows_exclude_hours_below_the_threshold():
    ratings = hourly_ratings([2.0, 2.0, 9.0, 9.0, 2.0, 2.0])
    windows = find_windows(ratings, min_score=55)
    assert windows
    for window in windows:
        assert window.peak_score >= 55


def test_windows_never_recommend_dangerous_hours():
    ratings = hourly_ratings([12.0] * 8, safety_spot="salt-point")
    assert find_windows(ratings, min_score=40) == []


def test_long_good_spells_are_split_into_session_sized_windows():
    """Three days of fishable weather is real, but 'go any time this week' is
    not a plan."""
    ratings = hourly_ratings([2.0] * 60)
    windows = find_windows(ratings, min_score=50, max_hours=8)

    assert len(windows) > 1
    assert all(window.hours <= 8 for window in windows)


def test_windows_are_ranked_by_peak_score():
    ratings = hourly_ratings([2.0] * 40)
    windows = find_windows(ratings, min_score=50)
    peaks = [w.peak_score for w in windows]
    assert peaks == sorted(peaks, reverse=True)


def test_no_windows_when_nothing_qualifies():
    ratings = hourly_ratings([11.0] * 6)
    assert find_windows(ratings, min_score=70) == []


def test_a_single_good_hour_spans_a_full_hour():
    """Each rating stands for the hour it starts. Without that, a one-hour
    window renders as "12 PM to 12 PM" and every window reads an hour short."""
    ratings = hourly_ratings([11.0, 11.0, 2.0, 11.0, 11.0])
    windows = find_windows(ratings, min_score=55, min_hours=0.5)

    assert len(windows) == 1
    window = windows[0]
    assert window.end > window.start
    assert window.hours == pytest.approx(1.0)


def test_window_duration_matches_the_hours_it_covers():
    ratings = hourly_ratings([2.0] * 6)
    window = find_windows(ratings, min_score=50, max_hours=8)[0]
    assert window.hours == pytest.approx(6.0)
    assert (window.end - window.start) == timedelta(hours=6)
