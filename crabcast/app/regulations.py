"""Season, limits and closure context for California recreational crab.

This module exists to stop you driving three hours to a closed fishery. It is
**not** authoritative and it is not legal advice. California crab regulations
change inside a season: the Director can delay an opener or restrict gear on
short notice under the whale-entanglement risk programme, and the public health
agency issues domoic acid advisories independently of any of that.

So the design here is deliberate: compute the *framework* (which zone a spot is
in, whether today falls inside the normal season window, what the standing
limits are), attach the official phone numbers and links to every answer, and
say plainly that the live closure state has to be checked before you go.

One point matters especially for this app: recreational **trap** restrictions
under the entanglement programme have historically left other gear — including
crab snares fished on hook and line — available when traps are not. That is
exactly when a snaring app earns its keep, and exactly when you must confirm
the current rule rather than trust a cached summary.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta

from .spots import SHORE_TARGET_LABELS, Spot

# --- official contacts -------------------------------------------------------

CDFW_CRAB_HOTLINE = "(831) 649-2801"
CDPH_SHELLFISH_LINE = "(800) 553-4133"

LINKS = {
    "cdfw_crab": "https://wildlife.ca.gov/Fishing/Ocean/Regulations/Crab",
    "cdfw_ocean_regs": "https://wildlife.ca.gov/Fishing/Ocean/Regulations",
    "cdfw_entanglement": "https://wildlife.ca.gov/Conservation/Marine/Whale-Safe-Fisheries",
    "cdfw_mpa": "https://wildlife.ca.gov/Conservation/Marine/MPAs",
    "cdph_biotoxin": "https://www.cdph.ca.gov/Programs/CEH/DRSEM/Pages/EMB/Shellfish/Shellfish-Biotoxin-Information.aspx",
    "licence": "https://wildlife.ca.gov/Licensing/Fishing",
    "buy_licence": "https://www.ca.wildlifelicense.com/InternetSales/",
}

# --- management zones --------------------------------------------------------
# California splits the coast into fishing zones for entanglement-risk
# management. Restrictions are announced by zone, so knowing which zone a spot
# sits in is what makes an announcement actionable.

CAPE_MENDOCINO_LAT = 40.44
SONOMA_MENDOCINO_LINE_LAT = 38.77
PIGEON_POINT_LAT = 37.18


@dataclass(frozen=True)
class Zone:
    number: int
    name: str
    bounds: str


ZONES = {
    1: Zone(1, "Zone 1", "California/Oregon border to Cape Mendocino"),
    2: Zone(2, "Zone 2", "Cape Mendocino to the Sonoma/Mendocino county line"),
    3: Zone(3, "Zone 3", "Sonoma/Mendocino county line to Pigeon Point"),
    4: Zone(4, "Zone 4", "Pigeon Point to Lopez Point"),
}


def zone_for_latitude(lat: float) -> Zone:
    if lat >= CAPE_MENDOCINO_LAT:
        return ZONES[1]
    if lat >= SONOMA_MENDOCINO_LINE_LAT:
        return ZONES[2]
    if lat >= PIGEON_POINT_LAT:
        return ZONES[3]
    return ZONES[4]


# --- species -----------------------------------------------------------------


@dataclass(frozen=True)
class SpeciesRules:
    key: str
    name: str
    daily_limit: str
    minimum_size: str
    season: str
    notes: str


DUNGENESS = SpeciesRules(
    key="dungeness",
    name="Dungeness crab",
    daily_limit="10 per person per day",
    minimum_size='5¾ inches across the widest part of the shell',
    season="Recreational season normally runs from the first Saturday in November through July 30",
    notes=(
        "Openers are routinely delayed north of the county lines for whale "
        "entanglement risk or domoic acid. Confirm the current status for your "
        "zone before you go."
    ),
)

ROCK_CRAB = SpeciesRules(
    key="rock_crab",
    name="Rock crab (red, brown, yellow)",
    daily_limit="35 per person per day, all species combined",
    minimum_size="4 inches across the widest part of the shell",
    season="Open year round",
    notes=(
        "The fallback when Dungeness is closed, and the main target on rocky "
        "ground. Still subject to health advisories and area closures."
    ),
)

SPECIES = (DUNGENESS, ROCK_CRAB)


def first_saturday_of_november(year: int) -> date:
    d = date(year, 11, 1)
    # weekday(): Monday is 0, Saturday is 5.
    return d + timedelta(days=(5 - d.weekday()) % 7)


def dungeness_season_window(for_date: date) -> tuple[date, date]:
    """The normal recreational Dungeness season containing or next following a date.

    The season straddles New Year, so a date in, say, March belongs to the
    season that opened the previous November.
    """
    opener_this_year = first_saturday_of_november(for_date.year)
    if for_date >= opener_this_year:
        return opener_this_year, date(for_date.year + 1, 7, 30)
    previous_opener = first_saturday_of_november(for_date.year - 1)
    return previous_opener, date(for_date.year, 7, 30)


@dataclass
class SeasonStatus:
    species: str
    in_normal_season: bool
    opens: str | None
    closes: str | None
    days_until_open: int | None
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def dungeness_status(for_date: date) -> SeasonStatus:
    opener, closer = dungeness_season_window(for_date)

    if opener <= for_date <= closer:
        return SeasonStatus(
            species="dungeness",
            in_normal_season=True,
            opens=opener.isoformat(),
            closes=closer.isoformat(),
            days_until_open=0,
            message=(
                f"Inside the normal recreational season (opened {opener:%B %-d, %Y}, "
                f"scheduled to close {closer:%B %-d, %Y}). This does not account for "
                "in-season delays or closures — check the current status for your zone."
            ),
        )

    next_opener = opener if for_date < opener else first_saturday_of_november(for_date.year)
    if next_opener < for_date:
        next_opener = first_saturday_of_november(for_date.year + 1)
    days = (next_opener - for_date).days

    return SeasonStatus(
        species="dungeness",
        in_normal_season=False,
        opens=next_opener.isoformat(),
        closes=None,
        days_until_open=days,
        message=(
            f"Outside the normal recreational Dungeness season. The next scheduled "
            f"opener is {next_opener:%B %-d, %Y} — {days} days away. Rock crab remains "
            "open year round."
        ),
    )


def rock_crab_status(for_date: date) -> SeasonStatus:
    return SeasonStatus(
        species="rock_crab",
        in_normal_season=True,
        opens=None,
        closes=None,
        days_until_open=0,
        message="Rock crab is open year round, subject to health advisories and area closures.",
    )


def snare_gear_note() -> str:
    return (
        "Crab snares are fished on hook and line, which is regulated separately "
        "from crab traps. When traps are restricted for whale entanglement risk, "
        "snares have historically stayed legal — but gear rules, hook counts and "
        "line limits all still apply, and any of this can change in season."
    )


def regulations_for_spot(spot: Spot, for_date: date | None = None) -> dict:
    """The regulatory picture for one spot on one day."""
    for_date = for_date or datetime.now().date()
    zone = zone_for_latitude(spot.lat)

    # Lead with whatever you are actually going to catch here. Around Monterey
    # Bay that is rock crab, and putting the Dungeness rules first would imply
    # a fishery that barely exists from the beach that far south.
    species = sorted(
        SPECIES,
        key=lambda s: 0 if s.key == spot.shore_target else 1,
    )

    return {
        "as_of": for_date.isoformat(),
        "zone": {"number": zone.number, "name": zone.name, "bounds": zone.bounds},
        "county": spot.county,
        "shore_target": spot.shore_target,
        "shore_target_label": SHORE_TARGET_LABELS[spot.shore_target],
        "season": {
            "dungeness": dungeness_status(for_date).to_dict(),
            "rock_crab": rock_crab_status(for_date).to_dict(),
        },
        "species": [asdict(s) for s in species],
        "licence": (
            "A California sport fishing licence with an ocean enhancement validation "
            "is required to take crab from shore if you are 16 or older. No licence "
            "is required on a California public pier, but every size and bag limit "
            "still applies there."
        ),
        "gear_note": snare_gear_note(),
        "verify": (
            "Regulations change in season and this summary is not authoritative. "
            f"Check the CDFW crab page and call the crab hotline at {CDFW_CRAB_HOTLINE} "
            f"and the CDPH shellfish line at {CDPH_SHELLFISH_LINE} before you fish."
        ),
        "hotlines": {
            "cdfw_crab": CDFW_CRAB_HOTLINE,
            "cdph_shellfish": CDPH_SHELLFISH_LINE,
        },
        "links": LINKS,
        "spot_warnings": list(spot.warnings),
    }
