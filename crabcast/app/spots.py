"""Shore-accessible crab snaring spots on the Northern California coast.

Each spot carries the metadata the scoring engine needs: which NDBC buoy and
NOAA tide station describe its water, which way the shore faces (so we can tell
onshore wind from offshore), what kind of ground you are standing on (which
drives the safety model), and which swell directions the headlands block.

Coordinates are approximate access points, good enough for gridded marine
forecasts. They are not a substitute for local knowledge, and nothing here is a
statement that a spot is open, legal, or safe on any given day.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Iterable


# --- Shore types -------------------------------------------------------------
# The ground you stand on changes both how much surf you can fish and how much
# surf can kill you. These constants are used by scoring.py.

SANDY_BEACH = "sandy_beach"
COBBLE_BEACH = "cobble_beach"
ROCKY_POINT = "rocky_point"
JETTY = "jetty"
PIER = "pier"
HARBOR = "harbor"

SHORE_TYPE_LABELS = {
    SANDY_BEACH: "Sandy beach",
    COBBLE_BEACH: "Cobble/gravel beach",
    ROCKY_POINT: "Rocky point / bluff",
    JETTY: "Jetty / breakwater",
    PIER: "Public pier",
    HARBOR: "Protected harbor",
}


@dataclass(frozen=True)
class Spot:
    """A place you can stand and throw a snare."""

    id: str
    name: str
    county: str
    lat: float
    lon: float
    shore_type: str

    # NDBC buoy for live wave/wind/water-temp observations.
    buoy_id: str
    # NOAA CO-OPS station for tide predictions and (sometimes) water temp.
    tide_station: str
    # True when the tide station is a distant reference rather than local:
    # the shape of the curve is right, the timing drifts by tens of minutes.
    tide_station_is_reference: bool = False

    # Compass bearing you face when you look at the open ocean, in degrees.
    # Wind blowing *from* the opposite bearing is offshore, which cleans up
    # the surf and makes casting easier.
    shore_facing_deg: int = 270

    # Swell direction sectors (from_deg, to_deg) that this spot is sheltered
    # from by a headland or breakwater, with the fraction of wave height that
    # actually gets in. (300, 360, 0.35) reads as "NW swell arrives at 35%".
    shelter: tuple[tuple[int, int, float], ...] = ()

    # USGS gauge for the river that muddies this spot after a storm.
    river_gauge: str | None = None
    river_name: str | None = None

    # How much fresh water it takes to blow the spot out, in cubic feet per
    # second. Rivers differ by an order of magnitude, so this is per-spot.
    river_blowout_cfs: float | None = None

    access: str = ""
    notes: str = ""
    # Hazards and restrictions worth reading before you drive three hours.
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["shore_type_label"] = SHORE_TYPE_LABELS.get(self.shore_type, self.shore_type)
        return d


# --- NDBC buoys --------------------------------------------------------------

BUOYS = {
    "46027": "St. Georges Point (Crescent City)",
    "46022": "Eel River (Humboldt)",
    "46014": "Point Arena",
    "46013": "Bodega Bay",
    "46026": "San Francisco",
}

# --- NOAA CO-OPS tide stations ----------------------------------------------
# Only long-record harmonic stations are used. Spots between them borrow the
# nearest one and are flagged with tide_station_is_reference.

TIDE_STATIONS = {
    "9419750": "Crescent City",
    "9418767": "North Spit, Humboldt Bay",
    "9416841": "Arena Cove",
    "9415020": "Point Reyes",
    "9414290": "San Francisco",
}


SPOTS: tuple[Spot, ...] = (
    Spot(
        id="crescent-city-harbor",
        name="Crescent City Harbor / B Street Pier",
        county="Del Norte",
        lat=41.7450,
        lon=-124.1840,
        shore_type=PIER,
        buoy_id="46027",
        tide_station="9419750",
        shore_facing_deg=225,
        shelter=((250, 360, 0.25), (0, 40, 0.25)),
        access="Paved parking, lit at night, restrooms in the harbor district.",
        notes=(
            "The all-weather option in Del Norte. The breakwater knocks down "
            "most of the swell, so this fishes when the open coast is a "
            "washing machine. Dungeness and rock crab both show up."
        ),
        warnings=(
            "No fishing licence is required on a California public pier, but "
            "every size and bag limit still applies.",
        ),
    ),
    Spot(
        id="crescent-city-south-beach",
        name="South Beach, Crescent City",
        county="Del Norte",
        lat=41.7270,
        lon=-124.1850,
        shore_type=SANDY_BEACH,
        buoy_id="46027",
        tide_station="9419750",
        shore_facing_deg=250,
        river_gauge="11532500",
        river_name="Smith River",
        river_blowout_cfs=12000,
        access="Pull-outs along US-101 south of town, short walk over the dune.",
        notes=(
            "Long open sand with a defined trough. Classic snaring beach when "
            "the surf lies down. Fishes best on a building tide into evening."
        ),
    ),
    Spot(
        id="wilson-creek-beach",
        name="Wilson Creek Beach (Klamath)",
        county="Del Norte",
        lat=41.6010,
        lon=-124.1040,
        shore_type=COBBLE_BEACH,
        buoy_id="46027",
        tide_station="9419750",
        tide_station_is_reference=True,
        shore_facing_deg=250,
        river_gauge="11530500",
        river_name="Klamath River",
        river_blowout_cfs=20000,
        access="Signed lot off US-101 at the mouth of Wilson Creek.",
        notes=(
            "Cobble beach with deep water close in, so you do not need a "
            "cannon to reach crab. The Klamath plume is the thing to watch: "
            "after a big rain the whole stretch goes brown and dead."
        ),
        warnings=("Steep cobble berm — the backwash will take your feet out.",),
    ),
    Spot(
        id="trinidad-state-beach",
        name="Trinidad State Beach",
        county="Humboldt",
        lat=41.0620,
        lon=-124.1470,
        shore_type=SANDY_BEACH,
        buoy_id="46022",
        tide_station="9418767",
        tide_station_is_reference=True,
        shore_facing_deg=230,
        shelter=((280, 360, 0.45), (0, 30, 0.45)),
        access="State beach lot in town, stairs to the sand.",
        notes=(
            "Trinidad Head blocks a good chunk of the northwest swell, which "
            "makes this one of the few open-coast beaches up here that stays "
            "fishable in a moderate NW pulse."
        ),
    ),
    Spot(
        id="humboldt-north-jetty",
        name="North Jetty, Samoa",
        county="Humboldt",
        lat=40.7660,
        lon=-124.2350,
        shore_type=JETTY,
        buoy_id="46022",
        tide_station="9418767",
        shore_facing_deg=270,
        river_gauge="11481000",
        river_name="Mad River",
        river_blowout_cfs=9000,
        access="Gravel lot at the end of New Navy Base Road.",
        notes=(
            "Deep water and hard tidal exchange out of Humboldt Bay. Crab "
            "stack up along the rock on a flood. One of the most productive "
            "snaring spots on the North Coast when it is safe."
        ),
        warnings=(
            "People have been swept off this jetty and killed. Do not walk out "
            "on the rocks in long-period swell, and never turn your back on it.",
        ),
    ),
    Spot(
        id="humboldt-south-jetty",
        name="South Jetty, Humboldt Bay",
        county="Humboldt",
        lat=40.7560,
        lon=-124.2260,
        shore_type=JETTY,
        buoy_id="46022",
        tide_station="9418767",
        shore_facing_deg=265,
        access="Paved road out past the Coast Guard station to the jetty lot.",
        notes=(
            "The mirror of the north jetty and usually less crowded. Same "
            "tidal push through the channel, same rules about staying off the "
            "outer rocks when it is big."
        ),
        warnings=("Sneaker waves break over the outer jetty without warning.",),
    ),
    Spot(
        id="centerville-beach",
        name="Centerville Beach, Ferndale",
        county="Humboldt",
        lat=40.5660,
        lon=-124.3520,
        shore_type=SANDY_BEACH,
        buoy_id="46022",
        tide_station="9418767",
        tide_station_is_reference=True,
        shore_facing_deg=260,
        river_gauge="11477000",
        river_name="Eel River",
        river_blowout_cfs=25000,
        access="County road west from Ferndale, big lot at the beach.",
        notes=(
            "Miles of open sand you can have to yourself midweek. Directly "
            "exposed — it takes the full swell — and the Eel plume shuts it "
            "down for days after a real storm."
        ),
    ),
    Spot(
        id="shelter-cove",
        name="Shelter Cove (Lost Coast)",
        county="Humboldt",
        lat=40.0260,
        lon=-124.0730,
        shore_type=ROCKY_POINT,
        buoy_id="46022",
        tide_station="9418767",
        tide_station_is_reference=True,
        shore_facing_deg=210,
        shelter=((280, 360, 0.4), (0, 30, 0.4)),
        access="Long winding drive in; fuel and lodging are limited, plan ahead.",
        notes=(
            "Point Delgada gives real shelter from northwest swell, so the "
            "cove fishes when the coast either side of it is unfishable. "
            "Rocky ground: pick a ledge with a safe retreat behind you."
        ),
        warnings=(
            "Remote. Cell coverage is patchy and help is a long way off.",
            "Tide predictions here are stepped off a distant reference "
            "station — treat the timing as approximate.",
        ),
    ),
    Spot(
        id="noyo-harbor-jetty",
        name="Noyo Harbor Jetty, Fort Bragg",
        county="Mendocino",
        lat=39.4250,
        lon=-123.8050,
        shore_type=JETTY,
        buoy_id="46014",
        tide_station="9416841",
        tide_station_is_reference=True,
        shore_facing_deg=270,
        shelter=((300, 360, 0.5), (0, 30, 0.5)),
        river_gauge="11468500",
        river_name="Noyo River",
        river_blowout_cfs=3000,
        access="Park in the harbor and walk out; the inside of the north jetty is easiest.",
        notes=(
            "Tidal flow through the Noyo mouth concentrates crab against the "
            "rock. The inside of the jetty is fishable in conditions that "
            "close the outside completely."
        ),
        warnings=("Stay off the outer rocks when a long-period swell is running.",),
    ),
    Spot(
        id="glass-beach-mackerricher",
        name="Glass Beach / MacKerricher, Fort Bragg",
        county="Mendocino",
        lat=39.4520,
        lon=-123.8130,
        shore_type=ROCKY_POINT,
        buoy_id="46014",
        tide_station="9416841",
        tide_station_is_reference=True,
        shore_facing_deg=275,
        access="Trailhead lots off Elm Street and along MacKerricher.",
        notes=(
            "Rock and pocket-cove ground with deep water tight to shore. Good "
            "rock crab habitat. Reads best on a small, clean, long-lull swell."
        ),
        warnings=(
            "Slick rock and surge channels. Check the take rules for any "
            "marine protected area boundaries before you fish.",
        ),
    ),
    Spot(
        id="point-arena-pier",
        name="Arena Cove Pier, Point Arena",
        county="Mendocino",
        lat=38.9120,
        lon=-123.7110,
        shore_type=PIER,
        buoy_id="46014",
        tide_station="9416841",
        shore_facing_deg=215,
        shelter=((280, 360, 0.4), (0, 30, 0.4)),
        access="Paved lot at the cove, pier is a short walk.",
        notes=(
            "Sits inside the cove with the point taking the edge off NW "
            "swell, and it is right next to the tide station, so the tide "
            "numbers here are as good as they get."
        ),
        warnings=("Public pier: no licence needed, but all limits still apply.",),
    ),
    Spot(
        id="gualala-point",
        name="Gualala Point",
        county="Sonoma",
        lat=38.7650,
        lon=-123.5350,
        shore_type=COBBLE_BEACH,
        buoy_id="46014",
        tide_station="9416841",
        tide_station_is_reference=True,
        shore_facing_deg=250,
        river_gauge="11467500",
        river_name="Gualala River",
        river_blowout_cfs=4000,
        access="Gualala Point Regional Park; day-use fee.",
        notes=(
            "River-mouth and cobble ground at the county line. Fishes well on "
            "a flood tide once the winter river has settled down."
        ),
    ),
    Spot(
        id="salt-point",
        name="Salt Point State Park",
        county="Sonoma",
        lat=38.5670,
        lon=-123.3310,
        shore_type=ROCKY_POINT,
        buoy_id="46013",
        tide_station="9416841",
        tide_station_is_reference=True,
        shore_facing_deg=240,
        access="Several signed pull-outs along Highway 1 inside the park.",
        notes=(
            "Textbook rocky-point crab ground with deep water close in — and "
            "textbook sneaker-wave terrain. Small, long-lull days only."
        ),
        warnings=(
            "Parts of Salt Point are inside marine protected areas where take "
            "is restricted or prohibited. Check the current CDFW MPA "
            "boundaries for the exact spot you plan to fish.",
            "Exposed rock benches. People are swept off this stretch of coast "
            "every year.",
        ),
    ),
    Spot(
        id="timber-cove-fort-ross",
        name="Timber Cove / Fort Ross",
        county="Sonoma",
        lat=38.5140,
        lon=-123.2450,
        shore_type=ROCKY_POINT,
        buoy_id="46013",
        tide_station="9416841",
        tide_station_is_reference=True,
        shore_facing_deg=235,
        shelter=((290, 360, 0.6),),
        access="Highway 1 pull-outs; some coves need a steep scramble.",
        notes=(
            "Pocket coves with a little shelter from straight NW swell. Rock "
            "crab ground, with Dungeness moving through on sand patches."
        ),
        warnings=("Steep, slick access trails. Not a place to fish alone at night.",),
    ),
    Spot(
        id="goat-rock-jenner",
        name="Goat Rock / Russian River Mouth, Jenner",
        county="Sonoma",
        lat=38.4420,
        lon=-123.1280,
        shore_type=SANDY_BEACH,
        buoy_id="46013",
        tide_station="9415020",
        tide_station_is_reference=True,
        shore_facing_deg=260,
        river_gauge="11467000",
        river_name="Russian River",
        river_blowout_cfs=8000,
        access="Goat Rock Road down to the beach lots.",
        notes=(
            "Deep water right off the sand at the river mouth. Genuinely good "
            "when it is calm and the river is low — and genuinely lethal when "
            "it is not."
        ),
        warnings=(
            "One of the most notorious sneaker-wave and rip-current beaches "
            "in California. Swimming is prohibited and people die here. Fish "
            "it only on small, short-period days and stay well up the beach.",
            "Harbor seal haul-out at the river mouth — keep your distance and "
            "do not fish through them.",
        ),
    ),
    Spot(
        id="doran-beach-bodega",
        name="Doran Beach & Jetty, Bodega Bay",
        county="Sonoma",
        lat=38.3120,
        lon=-123.0360,
        shore_type=JETTY,
        buoy_id="46013",
        tide_station="9415020",
        tide_station_is_reference=True,
        shore_facing_deg=200,
        shelter=((250, 360, 0.3), (0, 30, 0.3)),
        access="Sonoma County regional park, day-use fee, restrooms and camping.",
        notes=(
            "The most reliable snaring spot in Sonoma County. Bodega Head "
            "shelters it from NW swell, the jetty gives you deep water and "
            "hard tidal flow, and you can drive to within a cast of it."
        ),
        warnings=("The outer jetty tip takes real surf even when the beach looks calm.",),
    ),
    Spot(
        id="bodega-head",
        name="Bodega Head",
        county="Sonoma",
        lat=38.3030,
        lon=-123.0650,
        shore_type=ROCKY_POINT,
        buoy_id="46013",
        tide_station="9415020",
        tide_station_is_reference=True,
        shore_facing_deg=270,
        access="Paved lot on the headland, short walk to the bluff trails.",
        notes=(
            "Deep water off the rocks and a short walk from the car. Takes "
            "the swell full on the nose, so it needs a genuinely small day."
        ),
        warnings=(
            "Bluff edges and surge channels. Long-period swell washes the "
            "lower benches without warning.",
        ),
    ),
    Spot(
        id="dillon-beach",
        name="Dillon Beach / Lawson's Landing",
        county="Marin",
        lat=38.2510,
        lon=-122.9660,
        shore_type=SANDY_BEACH,
        buoy_id="46013",
        tide_station="9415020",
        shore_facing_deg=250,
        shelter=((200, 250, 0.6),),
        access="Private access at Dillon Beach and Lawson's Landing; fees apply.",
        notes=(
            "Sand beach just north of the Tomales Bay mouth with a good "
            "trough. Strong tidal current runs past the mouth — time it with "
            "the exchange rather than fighting it."
        ),
        warnings=(
            "The Tomales Bay mouth is a serious tidal race. Stay on the beach; "
            "this is a well-known white shark area.",
        ),
    ),
    Spot(
        id="stinson-beach",
        name="Stinson Beach",
        county="Marin",
        lat=37.9000,
        lon=-122.6400,
        shore_type=SANDY_BEACH,
        buoy_id="46026",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=230,
        shelter=((280, 360, 0.55),),
        access="National Park Service lot, restrooms, seasonal lifeguards.",
        notes=(
            "Easy, forgiving sand with some shelter from due-NW swell behind "
            "Duxbury Reef. A good place to learn the cast without standing on "
            "anything that can kill you."
        ),
    ),
    Spot(
        id="ocean-beach-sf",
        name="Ocean Beach, San Francisco",
        county="San Francisco",
        lat=37.7600,
        lon=-122.5120,
        shore_type=SANDY_BEACH,
        buoy_id="46026",
        tide_station="9414290",
        shore_facing_deg=265,
        access="Great Highway lots; easiest access is south of Sloat.",
        notes=(
            "Huge stretch of city beach with crab in the trough. The catch is "
            "that it is fully exposed and the sandbars make brutal rips."
        ),
        warnings=(
            "Severe rip currents and a steep swash at the south end. It is "
            "fishable far less often than it looks from the parking lot.",
        ),
    ),
    Spot(
        id="pacifica-pier",
        name="Pacifica Municipal Pier",
        county="San Mateo",
        lat=37.6380,
        lon=-122.4930,
        shore_type=PIER,
        buoy_id="46026",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=270,
        access="Street and lot parking at the foot of the pier; lit at night.",
        notes=(
            "Concrete pier out over deep water, open late, and it fishes in "
            "conditions that shut the beaches down. The reliable fallback at "
            "the southern end of this range."
        ),
        warnings=(
            "Public pier: no licence needed, but all size and bag limits and "
            "any crab closure still apply. The pier closes in large swell.",
        ),
    ),
)


SPOTS_BY_ID = {s.id: s for s in SPOTS}


def get_spot(spot_id: str) -> Spot | None:
    return SPOTS_BY_ID.get(spot_id)


def all_spots() -> Iterable[Spot]:
    return SPOTS


def spots_north_to_south() -> list[Spot]:
    return sorted(SPOTS, key=lambda s: -s.lat)
