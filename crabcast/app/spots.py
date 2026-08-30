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


# What is realistically on the end of your line, by latitude. See
# Spot.shore_target for why this is a gradient rather than a per-spot flag.
DUNGENESS_TARGET = "dungeness"
MIXED_TARGET = "mixed"
ROCK_CRAB_TARGET = "rock_crab"

SHORE_TARGET_LABELS = {
    DUNGENESS_TARGET: "Dungeness primarily, with rock crab mixed in",
    MIXED_TARGET: "Dungeness and rock crab both realistic",
    ROCK_CRAB_TARGET: (
        "Rock crab primarily — Dungeness are uncommon from shore this far south"
    ),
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

    @property
    def shore_target(self) -> str:
        """What you are realistically going to catch from this beach.

        Dungeness thin out markedly south of Point Reyes. They are still taken
        off Pacifica and Ocean Beach, but around Monterey Bay a shore-caught
        crab is almost always a red rock crab, and an app that implies
        otherwise is setting you up for a long blank evening.
        """
        if self.lat >= 38.0:
            return DUNGENESS_TARGET
        if self.lat >= 37.2:
            return MIXED_TARGET
        return ROCK_CRAB_TARGET

    def to_dict(self) -> dict:
        d = asdict(self)
        d["shore_type_label"] = SHORE_TYPE_LABELS.get(self.shore_type, self.shore_type)
        d["shore_target"] = self.shore_target
        d["shore_target_label"] = SHORE_TARGET_LABELS[self.shore_target]
        return d


# --- NDBC buoys --------------------------------------------------------------

BUOYS = {
    "46027": "St. Georges Point (Crescent City)",
    "46022": "Eel River (Humboldt)",
    "46014": "Point Arena",
    "46013": "Bodega Bay",
    "46026": "San Francisco",
    "46012": "Half Moon Bay",
    "46092": "Monterey Bay (MBARI M1)",
    "46042": "Monterey (27 NM west)",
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
    "9413450": "Monterey",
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
    Spot(
        id="pillar-point-harbor",
        name="Pillar Point Harbor, Half Moon Bay",
        county="San Mateo",
        lat=37.5025,
        lon=-122.4820,
        shore_type=HARBOR,
        buoy_id="46012",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=180,
        shelter=((240, 360, 0.15), (0, 40, 0.15)),
        access="Paved parking around the harbor, restrooms, open late.",
        notes=(
            "The breakwater makes this the most reliable all-weather spot on "
            "the San Mateo coast. Rock crab along the inside of the wall, and "
            "the occasional Dungeness on the sand inside the harbour mouth."
        ),
        warnings=(
            "Mavericks breaks just outside this harbour. The water inside can "
            "be glassy while the reef a few hundred yards away is unsurvivable "
            "— do not judge the outer coast from the harbour.",
        ),
    ),
    Spot(
        id="half-moon-bay-state-beach",
        name="Half Moon Bay State Beach (Francis)",
        county="San Mateo",
        lat=37.4640,
        lon=-122.4420,
        shore_type=SANDY_BEACH,
        buoy_id="46012",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=250,
        access="State beach lots at Francis, Venice and Dunes; day-use fee.",
        notes=(
            "Long, straight sand with an easy trough and parking right behind "
            "the dune. Fully exposed to west swell, so it wants a small day."
        ),
    ),
    Spot(
        id="pescadero-state-beach",
        name="Pescadero State Beach",
        county="San Mateo",
        lat=37.2640,
        lon=-122.4120,
        shore_type=SANDY_BEACH,
        buoy_id="46012",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=250,
        river_gauge="11162500",
        river_name="Pescadero Creek",
        river_blowout_cfs=1500,
        access="Three signed pull-outs on Highway 1 with short trails to the sand.",
        notes=(
            "Sand pockets between rock reefs, which is good crab ground and "
            "good tackle-eating ground in equal measure. The marsh behind it "
            "drains onto the beach after rain."
        ),
        warnings=("Rip currents pull hard against the reefs at either end.",),
    ),
    Spot(
        id="greyhound-rock",
        name="Greyhound Rock / Waddell Creek",
        county="Santa Cruz",
        lat=37.0950,
        lon=-122.2760,
        shore_type=COBBLE_BEACH,
        buoy_id="46042",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=230,
        access="County fishing-access lot on Highway 1, steep paved trail to the beach.",
        notes=(
            "Deep water close to the beach with reef either side. One of the "
            "better rock crab stretches on this piece of coast, and quiet "
            "midweek because of the walk back up."
        ),
        warnings=(
            "This is the windiest corner of the county — it is a kiteboarding "
            "destination for a reason. Check the afternoon wind before driving.",
        ),
    ),
    Spot(
        id="davenport-landing",
        name="Davenport Landing",
        county="Santa Cruz",
        lat=37.0190,
        lon=-122.2140,
        shore_type=COBBLE_BEACH,
        buoy_id="46042",
        tide_station="9414290",
        tide_station_is_reference=True,
        shore_facing_deg=215,
        shelter=((280, 360, 0.5),),
        access="Small signed lot at Davenport Landing Road; short walk to the cove.",
        notes=(
            "A pocket cove with a point on its north side that takes the edge "
            "off northwest swell, so it fishes on days the open beaches north "
            "of here are unfishable."
        ),
    ),
    Spot(
        id="santa-cruz-wharf",
        name="Santa Cruz Municipal Wharf",
        county="Santa Cruz",
        lat=36.9580,
        lon=-122.0170,
        shore_type=PIER,
        buoy_id="46092",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=180,
        shelter=((250, 360, 0.3), (0, 30, 0.3)),
        river_gauge="11161000",
        river_name="San Lorenzo River",
        river_blowout_cfs=3000,
        access="Drive out onto the wharf and park; restrooms and food, open late.",
        notes=(
            "You can park within a few feet of where you fish, which makes it "
            "the easiest crab spot in this guide. Lighthouse Point shelters it "
            "from west swell and it holds rock crab all year."
        ),
        warnings=(
            "Public wharf: no licence needed, but every size and bag limit "
            "still applies.",
            "Sea lions haul out under the wharf and will take a hooked crab. "
            "Do not feed them and give the haul-out a wide berth.",
        ),
    ),
    Spot(
        id="capitola-wharf",
        name="Capitola Wharf",
        county="Santa Cruz",
        lat=36.9720,
        lon=-121.9510,
        shore_type=PIER,
        buoy_id="46092",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=180,
        shelter=((250, 360, 0.3), (0, 30, 0.3)),
        access="Village parking then a short walk; the wharf closes overnight.",
        notes=(
            "Small, sheltered and consistent for rock crab. Tucked far enough "
            "into the bay that it stays fishable through most winter swells."
        ),
        warnings=(
            "The wharf has been closed for storm damage and repairs in recent "
            "years. Check it is open before you drive out.",
        ),
    ),
    Spot(
        id="seacliff-aptos",
        name="Seacliff State Beach, Aptos",
        county="Santa Cruz",
        lat=36.9720,
        lon=-121.9150,
        shore_type=SANDY_BEACH,
        buoy_id="46092",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=190,
        shelter=((260, 360, 0.4), (0, 30, 0.4)),
        access="State beach lot right on the sand; day-use fee.",
        notes=(
            "Sheltered east-bay sand you can drive to, with a gentle gradient "
            "and easy casting. A good place to learn the technique."
        ),
        warnings=(
            "Winter storms have repeatedly torn up the parking and the old "
            "pier here. Check the park is open.",
        ),
    ),
    Spot(
        id="sunset-state-beach",
        name="Sunset & Manresa State Beach",
        county="Santa Cruz",
        lat=36.8880,
        lon=-121.8330,
        shore_type=SANDY_BEACH,
        buoy_id="46092",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=240,
        river_gauge="11159000",
        river_name="Pajaro River",
        river_blowout_cfs=4000,
        access="State beach lots off San Andreas Road; stairs over the dunes.",
        notes=(
            "Miles of open sand along the bottom of the bay with a well "
            "defined trough. Emptier than anywhere else in the county, and "
            "more exposed for it."
        ),
    ),
    Spot(
        id="moss-landing-jetty",
        name="Moss Landing Jetty",
        county="Monterey",
        lat=36.8030,
        lon=-121.7890,
        shore_type=JETTY,
        buoy_id="46092",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=270,
        shelter=((300, 360, 0.6),),
        access="Parking at the harbour and the state beach either side of the mouth.",
        notes=(
            "Hard tidal exchange runs through the Elkhorn Slough mouth and "
            "concentrates crab against the rock. The head of the Monterey "
            "Canyon sits just offshore, so deep water is unusually close."
        ),
        warnings=(
            "Sea otters work this channel constantly. They are federally "
            "protected: give them room, and reel in rather than let a snare "
            "sit if one moves through your water.",
            "The current through the mouth runs hard enough to sweep gear and "
            "people. Fish it near the slack, not mid-exchange.",
        ),
    ),
    Spot(
        id="marina-state-beach",
        name="Marina State Beach",
        county="Monterey",
        lat=36.6900,
        lon=-121.8100,
        shore_type=SANDY_BEACH,
        buoy_id="46042",
        tide_station="9413450",
        tide_station_is_reference=True,
        shore_facing_deg=285,
        river_gauge="11152500",
        river_name="Salinas River",
        river_blowout_cfs=5000,
        access="State beach lot at the end of Reservation Road, boardwalk to the sand.",
        notes=(
            "Steep beach dropping straight into deep water, so you do not need "
            "distance. That same steepness is what makes it dangerous."
        ),
        warnings=(
            "One of the most hazardous beaches in the state: a steep face, "
            "violent shorebreak and severe rips. People drown here. Stay well "
            "up the sand and never wade.",
        ),
    ),
    Spot(
        id="monterey-wharf",
        name="Monterey Municipal Wharf II",
        county="Monterey",
        lat=36.6050,
        lon=-121.8880,
        shore_type=PIER,
        buoy_id="46042",
        tide_station="9413450",
        shore_facing_deg=30,
        shelter=((230, 360, 0.12), (0, 60, 0.12)),
        access="Drive onto the working wharf and park; open early and late.",
        notes=(
            "The most protected spot in this entire guide. The Monterey "
            "Peninsula wraps around to the west and the wharf faces north into "
            "the bay, so a big northwest swell barely registers here. It is "
            "the place to go when the whole coast is closed out, and it sits "
            "right next to its own tide station."
        ),
        warnings=(
            "Public wharf: no licence needed, but all limits still apply.",
            "Much of the Monterey Peninsula shoreline west of here sits inside "
            "marine protected areas where take is restricted or prohibited. "
            "Check current CDFW MPA boundaries before fishing anywhere along "
            "Pacific Grove, Asilomar, Carmel Bay or Point Lobos.",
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
