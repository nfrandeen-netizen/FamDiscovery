"""Integrity of the spot database.

These are cheap invariants, but a typo in a buoy id or a longitude sign is
exactly the kind of thing that silently produces a confident wrong answer.
"""

import pytest

from app.spots import (
    BUOYS,
    SHORE_TYPE_LABELS,
    SPOTS,
    TIDE_STATIONS,
    get_spot,
    spots_north_to_south,
)


def test_spot_ids_are_unique():
    ids = [s.id for s in SPOTS]
    assert len(ids) == len(set(ids))


def test_every_spot_is_on_the_northern_california_coast():
    for spot in SPOTS:
        # Pigeon Point to the Oregon border, and west of the Central Valley.
        assert 37.0 < spot.lat < 42.1, spot.id
        assert -125.0 < spot.lon < -122.0, spot.id


def test_every_spot_references_a_known_buoy_and_tide_station():
    for spot in SPOTS:
        assert spot.buoy_id in BUOYS, spot.id
        assert spot.tide_station in TIDE_STATIONS, spot.id


def test_every_spot_has_a_known_shore_type():
    for spot in SPOTS:
        assert spot.shore_type in SHORE_TYPE_LABELS, spot.id


def test_shore_facing_bearings_are_valid_compass_directions():
    for spot in SPOTS:
        assert 0 <= spot.shore_facing_deg < 360, spot.id


def test_shelter_sectors_are_well_formed():
    for spot in SPOTS:
        for start, end, factor in spot.shelter:
            assert 0 <= start <= 360 and 0 <= end <= 360, spot.id
            assert 0 < factor <= 1.0, spot.id


def test_river_gauges_come_with_a_blowout_threshold():
    """A gauge without a threshold cannot be scored, so the two travel together."""
    for spot in SPOTS:
        if spot.river_gauge:
            assert spot.river_name, spot.id
            assert spot.river_blowout_cfs and spot.river_blowout_cfs > 0, spot.id


def test_every_spot_has_notes_for_a_human():
    for spot in SPOTS:
        assert spot.notes.strip(), spot.id


def test_dangerous_spots_carry_explicit_warnings():
    """The rocky points and jetties in this list have all put people in the
    water. None of them should ship without a warning attached."""
    for spot_id in (
        "salt-point", "bodega-head", "goat-rock-jenner",
        "humboldt-north-jetty", "humboldt-south-jetty",
    ):
        assert get_spot(spot_id).warnings, spot_id


def test_ordering_runs_north_to_south():
    latitudes = [s.lat for s in spots_north_to_south()]
    assert latitudes == sorted(latitudes, reverse=True)


def test_get_spot_returns_none_for_an_unknown_id():
    assert get_spot("not-a-real-spot") is None


def test_to_dict_includes_a_human_readable_shore_type():
    payload = get_spot("salt-point").to_dict()
    assert payload["shore_type_label"] == "Rocky point / bluff"
