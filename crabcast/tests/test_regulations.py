"""Season windows, management zones and the limits summary."""

from datetime import date

import pytest

from app.regulations import (
    ZONES,
    dungeness_season_window,
    dungeness_status,
    first_saturday_of_november,
    regulations_for_spot,
    zone_for_latitude,
)
from app.spots import SPOTS, get_spot


@pytest.mark.parametrize(
    "year,expected",
    [(2025, date(2025, 11, 1)), (2026, date(2026, 11, 7)),
     (2027, date(2027, 11, 6)), (2028, date(2028, 11, 4))],
)
def test_first_saturday_of_november(year, expected):
    result = first_saturday_of_november(year)
    assert result == expected
    assert result.weekday() == 5


def test_season_window_straddles_new_year():
    """A date in March belongs to the season that opened the previous November,
    not the one that has not started yet."""
    opener, closer = dungeness_season_window(date(2027, 3, 1))
    assert opener == date(2026, 11, 7)
    assert closer == date(2027, 7, 30)


def test_inside_the_season_in_december():
    status = dungeness_status(date(2026, 12, 15))
    assert status.in_normal_season


def test_outside_the_season_in_late_summer():
    status = dungeness_status(date(2026, 8, 30))
    assert not status.in_normal_season
    assert status.opens == "2026-11-07"
    assert status.days_until_open == 69


def test_the_day_after_the_close_is_out_of_season():
    assert not dungeness_status(date(2027, 7, 31)).in_normal_season
    assert dungeness_status(date(2027, 7, 30)).in_normal_season


def test_the_opener_itself_is_in_season():
    assert dungeness_status(date(2026, 11, 7)).in_normal_season


@pytest.mark.parametrize(
    "spot_id,zone_number",
    [
        ("crescent-city-harbor", 1),   # Del Norte, north of Cape Mendocino
        ("centerville-beach", 1),      # 40.57 N, still north of the cape
        ("shelter-cove", 2),           # south of Cape Mendocino
        ("point-arena-pier", 2),       # Mendocino County
        ("doran-beach-bodega", 3),     # Sonoma, south of the county line
        ("pacifica-pier", 3),          # San Mateo, north of Pigeon Point
        ("pescadero-state-beach", 3),  # 37.26 N, still north of Pigeon Point
        ("santa-cruz-wharf", 4),       # south of Pigeon Point
        ("monterey-wharf", 4),         # Monterey Bay
    ],
)
def test_spots_map_to_the_right_management_zone(spot_id, zone_number):
    assert zone_for_latitude(get_spot(spot_id).lat).number == zone_number


def test_every_spot_lands_in_a_known_zone():
    for spot in SPOTS:
        assert zone_for_latitude(spot.lat).number in ZONES


def test_regulations_payload_always_carries_the_verify_warning():
    """Rules change in season. Every response has to say so."""
    regs = regulations_for_spot(get_spot("doran-beach-bodega"), date(2026, 12, 1))

    assert "not authoritative" in regs["verify"]
    assert regs["hotlines"]["cdfw_crab"]
    assert regs["hotlines"]["cdph_shellfish"]
    assert regs["links"]["cdfw_crab"].startswith("https://")


def test_regulations_include_both_species_and_the_snare_gear_note():
    regs = regulations_for_spot(get_spot("salt-point"), date(2026, 12, 1))
    keys = {s["key"] for s in regs["species"]}

    assert keys == {"dungeness", "rock_crab"}
    assert "snare" in regs["gear_note"].lower()
    assert regs["season"]["rock_crab"]["in_normal_season"] is True


def test_spot_warnings_are_carried_through_to_the_regulations_payload():
    regs = regulations_for_spot(get_spot("salt-point"), date(2026, 12, 1))
    assert any("protected area" in w.lower() for w in regs["spot_warnings"])


def test_regulations_lead_with_the_species_you_will_actually_catch():
    north = regulations_for_spot(get_spot("humboldt-north-jetty"), date(2026, 12, 1))
    south = regulations_for_spot(get_spot("monterey-wharf"), date(2026, 12, 1))

    assert north["species"][0]["key"] == "dungeness"
    assert south["species"][0]["key"] == "rock_crab"
    assert south["shore_target"] == "rock_crab"
    assert "uncommon" in south["shore_target_label"]


def test_out_of_season_dungeness_still_leaves_rock_crab_open_in_the_south():
    """Late summer closes Dungeness statewide. In Monterey Bay that changes
    very little, because rock crab was the realistic target anyway."""
    regs = regulations_for_spot(get_spot("santa-cruz-wharf"), date(2026, 8, 30))

    assert regs["season"]["dungeness"]["in_normal_season"] is False
    assert regs["season"]["rock_crab"]["in_normal_season"] is True
    assert regs["species"][0]["key"] == "rock_crab"
