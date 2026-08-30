"""Integrity of the spot database.

These are cheap invariants, but a typo in a buoy id or a longitude sign is
exactly the kind of thing that silently produces a confident wrong answer.
"""

import pytest

from app.spots import (
    BUOYS,
    SHORE_TARGET_LABELS,
    SHORE_TYPE_LABELS,
    SPOTS,
    TIDE_STATIONS,
    get_spot,
    spots_north_to_south,
)


def test_spot_ids_are_unique():
    ids = [s.id for s in SPOTS]
    assert len(ids) == len(set(ids))


def test_every_spot_is_on_the_california_coast_this_app_covers():
    for spot in SPOTS:
        # Monterey to the Oregon border, and west of the Central Valley.
        # The eastern bound is loose because the bottom of Monterey Bay sits
        # further east than any of the open-coast spots.
        assert 36.4 < spot.lat < 42.1, spot.id
        assert -125.0 < spot.lon < -121.7, spot.id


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


def test_the_whole_range_from_del_norte_to_monterey_is_covered():
    counties = {s.county for s in SPOTS}
    for county in (
        "Del Norte", "Humboldt", "Mendocino", "Sonoma", "Marin",
        "San Francisco", "San Mateo", "Santa Cruz", "Monterey",
    ):
        assert county in counties, county


def test_shore_target_follows_the_biogeographic_gradient():
    """Dungeness thin out south of Point Reyes and are uncommon from the beach
    around Monterey Bay. Implying otherwise sets somebody up for a blank."""
    assert get_spot("humboldt-north-jetty").shore_target == "dungeness"
    assert get_spot("doran-beach-bodega").shore_target == "dungeness"
    assert get_spot("pacifica-pier").shore_target == "mixed"
    assert get_spot("santa-cruz-wharf").shore_target == "rock_crab"
    assert get_spot("monterey-wharf").shore_target == "rock_crab"


def test_every_shore_target_has_a_label():
    for spot in SPOTS:
        assert spot.shore_target in SHORE_TARGET_LABELS, spot.id
        assert spot.to_dict()["shore_target_label"], spot.id


def test_monterey_bay_spots_are_sheltered_from_northwest_swell():
    """The peninsula wraps around the south end of the bay. A model that let a
    big NW swell into Monterey Wharf at full height would be plainly wrong."""
    from app.scoring import effective_wave_height_ft

    for spot_id in ("monterey-wharf", "santa-cruz-wharf", "capitola-wharf"):
        spot = get_spot(spot_id)
        assert effective_wave_height_ft(spot, 12.0, 315) < 6.0, spot_id
