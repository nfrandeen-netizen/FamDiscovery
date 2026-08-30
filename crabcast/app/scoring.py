"""The scoring engine: turn raw ocean data into a decision.

Two questions get answered separately here, and the separation is deliberate.

**Is it safe?** A safety assessment driven by surf height, swell period and the
ground you are standing on. This coast kills people every year — almost always
somebody standing on rock or on a steep beach when a long-period set arrives.
Safety is not one factor among nine; it is a gate that caps everything else.

**Is it worth going?** A weighted score over the factors that actually move
crab and let you fish for them: surf, tide, wind, sea state, water temperature,
freshwater runoff, light, weather and pressure.

Every factor returns its own 0-100 sub-score plus a plain-English line, so the
app can always tell you *why* — a number nobody can interrogate is worse than
no number. Factors whose inputs are missing are marked unavailable and their
weight is redistributed rather than silently scored as average.

The weights and curves encode conventional shore-crabbing wisdom for this
coast. They are a starting point tuned by judgement, not a fitted model, and
the app says so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .astronomy import MoonInfo, light_phase, moon_info
from .sources.noaa_tides import EBB, FLOOD, SLACK, TideState
from .spots import (
    COBBLE_BEACH,
    HARBOR,
    JETTY,
    PIER,
    ROCKY_POINT,
    SANDY_BEACH,
    Spot,
)

# --- safety levels -----------------------------------------------------------

SAFETY_LOW = "low"
SAFETY_MODERATE = "moderate"
SAFETY_HIGH = "high"
SAFETY_EXTREME = "extreme"

SAFETY_ORDER = (SAFETY_LOW, SAFETY_MODERATE, SAFETY_HIGH, SAFETY_EXTREME)

SAFETY_LABELS = {
    SAFETY_LOW: "Low risk",
    SAFETY_MODERATE: "Use caution",
    SAFETY_HIGH: "Dangerous",
    SAFETY_EXTREME: "Do not go",
}

# The most a spot can score once safety is taken into account. A perfect tide
# on a lethal day is still a lethal day.
SAFETY_SCORE_CAP = {
    SAFETY_LOW: 100.0,
    SAFETY_MODERATE: 88.0,
    SAFETY_HIGH: 38.0,
    SAFETY_EXTREME: 12.0,
}

EXPOSED_SHORE_TYPES = {SANDY_BEACH, COBBLE_BEACH, ROCKY_POINT, JETTY}
SHELTERED_SHORE_TYPES = {PIER, HARBOR}


def _interp(x: float, points: list[tuple[float, float]]) -> float:
    """Piecewise-linear interpolation over (input, score) breakpoints.

    Clamps at both ends, so a curve only has to describe the interesting range.
    """
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _angle_in_sector(angle: float, start: float, end: float) -> bool:
    """Sector membership that handles wrap-around past 360 degrees."""
    angle %= 360
    start %= 360
    end %= 360
    if start <= end:
        return start <= angle <= end
    return angle >= start or angle <= end


def compass_point(degrees: float | None) -> str | None:
    if degrees is None:
        return None
    names = (
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    )
    return names[int((degrees % 360) / 22.5 + 0.5) % 16]


def effective_wave_height_ft(
    spot: Spot, wave_height_ft: float, swell_direction_deg: float | None
) -> float:
    """Open-ocean wave height reduced by whatever the spot hides behind.

    A buoy sits in open water; a cove behind a headland sees a fraction of it.
    With no swell direction we cannot tell whether the shelter applies, so we
    take the cautious route and assume it does not.
    """
    if swell_direction_deg is None or not spot.shelter:
        return wave_height_ft
    for start, end, factor in spot.shelter:
        if _angle_in_sector(swell_direction_deg, start, end):
            return wave_height_ft * factor
    return wave_height_ft


# --- safety ------------------------------------------------------------------


@dataclass
class SafetyAssessment:
    level: str
    label: str
    risk_points: float
    sneaker_wave_risk: bool
    reasons: list[str] = field(default_factory=list)
    advice: str = ""

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "label": self.label,
            "risk_points": round(self.risk_points, 2),
            "sneaker_wave_risk": self.sneaker_wave_risk,
            "reasons": self.reasons,
            "advice": self.advice,
            "score_cap": SAFETY_SCORE_CAP[self.level],
        }


def assess_safety(
    spot: Spot,
    effective_surf_ft: float | None,
    swell_period_s: float | None,
    tide: TideState | None,
) -> SafetyAssessment:
    """Rate how likely this spot is to hurt you right now.

    Risk accumulates in points: surf height sets the base, long-period swell
    escalates it (the energy in a wave grows with its period, and long-period
    sets are exactly the ones that arrive out of nowhere), the ground you stand
    on modifies it, and a flooding tide against rock adds the risk of being cut
    off from your exit.
    """
    reasons: list[str] = []

    if effective_surf_ft is None:
        return SafetyAssessment(
            level=SAFETY_MODERATE,
            label=SAFETY_LABELS[SAFETY_MODERATE],
            risk_points=2.0,
            sneaker_wave_risk=False,
            reasons=["No wave data available — assume caution until you can see the water."],
            advice="Watch the water for a full 20 minutes before committing to a spot.",
        )

    surf = effective_surf_ft
    points = _interp(surf, [(0, 0.0), (3, 0.6), (5, 1.6), (7, 2.6), (9, 3.6), (12, 4.6)])
    reasons.append(f"{surf:.1f} ft of surf at the spot.")

    period = swell_period_s or 0.0
    sneaker = False
    if surf >= 3.0 and period >= 17:
        points += 2.0
        sneaker = True
        reasons.append(
            f"{period:.0f}-second swell — very long period. Sets arrive far apart "
            "and run much further up the beach than the waves in between."
        )
    elif surf >= 3.0 and period >= 14:
        points += 1.0
        sneaker = True
        reasons.append(
            f"{period:.0f}-second swell. Long-period groundswell washes higher "
            "than it looks, with long lulls that lure you down the beach."
        )
    elif surf >= 4.0 and period >= 12:
        points += 0.5
        sneaker = True
        reasons.append(f"{period:.0f}-second swell at {surf:.1f} ft — respect the sets.")

    if spot.shore_type == ROCKY_POINT:
        points += 1.0
        reasons.append("Rock benches and surge channels: no safe margin if a set catches you.")
    elif spot.shore_type == JETTY:
        points += 1.0
        reasons.append("Jetty rock is slick and waves break over it without warning.")
    elif spot.shore_type == COBBLE_BEACH:
        points += 0.5
        reasons.append("Steep cobble with heavy backwash underfoot.")
    elif spot.shore_type in SHELTERED_SHORE_TYPES:
        points -= 1.5

    if (
        tide is not None
        and tide.direction == FLOOD
        and surf >= 4.0
        and spot.shore_type in {ROCKY_POINT, JETTY, COBBLE_BEACH}
    ):
        points += 0.5
        reasons.append(
            "Flooding tide onto rock — the ledge you walked out on may not be "
            "there when you turn around."
        )

    points = max(0.0, points)

    if points >= 4.0:
        level = SAFETY_EXTREME
    elif points >= 2.6:
        level = SAFETY_HIGH
    elif points >= 1.2:
        level = SAFETY_MODERATE
    else:
        level = SAFETY_LOW

    # A pier or harbour is a different kind of place. It can be unpleasant and
    # it can close, but it is not the rock bench that gets people killed.
    if spot.shore_type in SHELTERED_SHORE_TYPES and level in (SAFETY_HIGH, SAFETY_EXTREME):
        level = SAFETY_MODERATE
        reasons.append(
            "Sheltered structure, so the risk is lower than the open coast — but "
            "piers do close in big swell. Check before you drive out."
        )

    advice = {
        SAFETY_LOW: "Normal coastal caution. Never turn your back on the ocean.",
        SAFETY_MODERATE: (
            "Watch the water for 20 minutes before you commit, stay above the "
            "high wet line, and keep an exit behind you."
        ),
        SAFETY_HIGH: (
            "Stay off rocks, jetties and the lower beach entirely. If you fish "
            "at all, fish a protected harbour or pier instead."
        ),
        SAFETY_EXTREME: (
            "Do not fish the open coast today. No crab is worth this. Wait for "
            "the swell to drop or find a protected harbour."
        ),
    }[level]

    return SafetyAssessment(
        level=level,
        label=SAFETY_LABELS[level],
        risk_points=points,
        sneaker_wave_risk=sneaker,
        reasons=reasons,
        advice=advice,
    )


# --- condition snapshot ------------------------------------------------------


@dataclass
class Snapshot:
    """Everything known about one spot at one instant, in imperial units."""

    spot: Spot
    when: datetime

    wave_height_ft: float | None = None
    swell_period_s: float | None = None
    swell_direction_deg: float | None = None
    wind_wave_height_ft: float | None = None
    swell_height_ft: float | None = None

    wind_speed_mph: float | None = None
    wind_gust_mph: float | None = None
    wind_direction_deg: float | None = None

    water_temp_f: float | None = None
    air_temp_f: float | None = None

    pressure_hpa: float | None = None
    pressure_tendency_hpa: float | None = None

    precipitation_in: float | None = None
    precipitation_probability: float | None = None
    cloud_cover_pct: float | None = None
    visibility_mi: float | None = None

    tide: TideState | None = None
    river_discharge_cfs: float | None = None

    # Where each field came from, for the "why should I believe this" panel.
    provenance: dict = field(default_factory=dict)

    @property
    def effective_surf_ft(self) -> float | None:
        if self.wave_height_ft is None:
            return None
        return effective_wave_height_ft(
            self.spot, self.wave_height_ft, self.swell_direction_deg
        )

    @property
    def moon(self) -> MoonInfo:
        return moon_info(self.when)

    @property
    def light(self) -> str:
        return light_phase(self.when, self.spot.lat, self.spot.lon)


@dataclass
class Factor:
    key: str
    label: str
    score: float | None
    weight: float
    summary: str
    available: bool = True

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "score": round(self.score, 1) if self.score is not None else None,
            "weight": round(self.weight, 3),
            "summary": self.summary,
            "available": self.available,
        }


BASE_WEIGHTS = {
    "surf": 0.30,
    "tide": 0.22,
    "wind": 0.13,
    "sea_state": 0.08,
    "water_temp": 0.09,
    "runoff": 0.06,
    "light": 0.07,
    "weather": 0.03,
    "pressure": 0.02,
}


def _unavailable(key: str, label: str, why: str) -> Factor:
    return Factor(
        key=key,
        label=label,
        score=None,
        weight=BASE_WEIGHTS[key],
        summary=why,
        available=False,
    )


# --- individual factors ------------------------------------------------------


def score_surf(snap: Snapshot) -> Factor:
    """Can you actually fish it?

    Snaring wants your weight to sit still on the bottom long enough for a crab
    to walk into the loops. Surf rolls the weight, buries the snare and drags
    slack into the line, so beyond a few feet the technique simply stops
    working — well before it becomes dangerous.
    """
    surf = snap.effective_surf_ft
    if surf is None:
        return _unavailable("surf", "Surf", "No wave height from the buoy or the model.")

    if snap.spot.shore_type in SHELTERED_SHORE_TYPES:
        # From a pier you are above the surf, dropping straight into deep
        # water, so height matters far less until the structure itself closes.
        score = _interp(
            surf,
            [(0, 100), (4, 98), (6, 88), (8, 70), (10, 46), (12, 25), (15, 8), (18, 0)],
        )
    else:
        score = _interp(
            surf,
            [
                (0, 100), (1.5, 100), (2, 96), (2.5, 91), (3, 84), (3.5, 74),
                (4, 63), (5, 45), (6, 29), (7, 17), (8, 9), (10, 2), (12, 0),
            ],
        )

    sheltered_note = ""
    if (
        snap.wave_height_ft is not None
        and abs(surf - snap.wave_height_ft) > 0.3
    ):
        sheltered_note = (
            f" ({snap.wave_height_ft:.1f} ft offshore, knocked down by the headland)"
        )

    if surf < 2:
        text = f"{surf:.1f} ft — flat enough to fish anywhere"
    elif surf < 3:
        text = f"{surf:.1f} ft — comfortable snaring surf"
    elif surf < 4:
        text = f"{surf:.1f} ft — workable, expect to lose some casts"
    elif surf < 6:
        text = f"{surf:.1f} ft — hard to hold bottom; the snare will roll"
    else:
        text = f"{surf:.1f} ft — too much water moving to fish a snare"

    return Factor("surf", "Surf", score, BASE_WEIGHTS["surf"], text + sheltered_note)


def score_tide(snap: Snapshot) -> Factor:
    """Where you are in the tide, and how hard it is running.

    Two things matter. Water level: crab follow the tide up to feed, so a beach
    that is dry at low is holding crab within casting range near high. And
    exchange: some current moves scent and moves crab, but a big spring
    exchange sweeps your line into a bow you cannot feel a bite through.
    """
    tide = snap.tide
    if tide is None:
        return _unavailable("tide", "Tide", "No tide predictions for this station.")

    cycle_range = tide.cycle_range_ft
    if cycle_range and cycle_range > 0.1 and tide.previous_event and tide.next_event:
        low_h = min(tide.previous_event.height_ft, tide.next_event.height_ft)
        level_frac = _clamp((tide.height_ft - low_h) / cycle_range, 0.0, 1.0)
    else:
        level_frac = 0.5

    if snap.spot.shore_type == ROCKY_POINT:
        # On rock you want water over the ledges but not a flooded bench you
        # cannot retreat across, so the sweet spot sits below full high.
        stage = _interp(level_frac, [(0, 45), (0.4, 78), (0.6, 96), (0.8, 100), (1.0, 82)])
    elif snap.spot.shore_type in SHELTERED_SHORE_TYPES:
        # Deep water under you regardless; it is the moving water that matters.
        stage = _interp(level_frac, [(0, 66), (0.5, 85), (1.0, 95)])
    else:
        stage = _interp(level_frac, [(0, 38), (0.3, 62), (0.6, 86), (0.85, 99), (1.0, 100)])

    if tide.direction == FLOOD:
        stage += 8
        direction_text = "flooding"
    elif tide.direction == EBB:
        stage -= 4
        direction_text = "ebbing"
    else:
        direction_text = "near slack"
    stage = _clamp(stage)

    exchange_source = cycle_range if cycle_range is not None else 3.5
    exchange = _interp(
        exchange_source,
        [(0, 45), (1.0, 58), (2.0, 78), (3.0, 96), (4.5, 100), (6.0, 86), (7.5, 68), (9.0, 52)],
    )

    score = 0.72 * stage + 0.28 * exchange

    parts = [f"{tide.height_ft:.1f} ft and {direction_text}"]
    if tide.hours_to_next_high is not None and tide.hours_to_next_high < 6:
        parts.append(f"high in {tide.hours_to_next_high:.1f} h")
    elif tide.hours_to_next_low is not None and tide.hours_to_next_low < 6:
        parts.append(f"low in {tide.hours_to_next_low:.1f} h")
    if cycle_range is not None:
        parts.append(f"{cycle_range:.1f} ft exchange")

    return Factor("tide", "Tide", score, BASE_WEIGHTS["tide"], ", ".join(parts))


def score_wind(snap: Snapshot) -> Factor:
    """Wind is mostly a casting and line-management problem.

    Offshore wind flattens the surf face and lets you throw; onshore wind piles
    up chop and puts a belly in your line. The direction bonus is deliberately
    small next to raw speed — at 25 mph it does not matter where it is from.
    """
    speed = snap.wind_speed_mph
    if speed is None:
        return _unavailable("wind", "Wind", "No wind observation available.")

    score = _interp(
        speed,
        [(0, 100), (5, 99), (8, 93), (12, 79), (15, 66), (20, 43), (25, 23), (30, 9), (38, 0)],
    )

    direction_text = ""
    if snap.wind_direction_deg is not None:
        # Wind direction is the bearing the wind comes *from*. Offshore wind
        # comes from inland, i.e. from the bearing opposite the ocean.
        offshore_bearing = (snap.spot.shore_facing_deg + 180) % 360
        delta = math.radians(((snap.wind_direction_deg - offshore_bearing + 180) % 360) - 180)
        offshore_ness = math.cos(delta)
        score = _clamp(score + 10.0 * offshore_ness)
        if offshore_ness > 0.4:
            direction_text = f" {compass_point(snap.wind_direction_deg)}, offshore — clean"
        elif offshore_ness < -0.4:
            direction_text = f" {compass_point(snap.wind_direction_deg)}, onshore — chop"
        else:
            direction_text = f" {compass_point(snap.wind_direction_deg)}, cross-shore"

    if snap.wind_gust_mph is not None and snap.wind_gust_mph > speed + 12:
        score = _clamp(score - 6)

    return Factor(
        "wind", "Wind", score, BASE_WEIGHTS["wind"], f"{speed:.0f} mph{direction_text}"
    )


def score_sea_state(snap: Snapshot) -> Factor:
    """Clean groundswell or confused junk?

    Mid-period swell is orderly: it comes in sets with lulls you can fish. Short
    wind chop is relentless and drags your line sideways; very long period
    surges hard and sucks back off the beach. A sea with more wind-wave than
    swell in it is a washing machine at any height.
    """
    period = snap.swell_period_s
    if period is None:
        return _unavailable("sea_state", "Sea state", "No wave period reported.")

    score = _interp(
        period,
        [(3, 40), (5, 50), (7, 62), (9, 85), (11, 100), (13, 96), (15, 76), (17, 56), (20, 38)],
    )

    note = ""
    if (
        snap.wind_wave_height_ft is not None
        and snap.swell_height_ft is not None
        and snap.wind_wave_height_ft > snap.swell_height_ft
        and (snap.wave_height_ft or 0) > 3
    ):
        score *= 0.8
        note = ", wind-driven and confused"

    if period < 8:
        text = f"{period:.0f}s — short wind chop{note}"
    elif period <= 14:
        text = f"{period:.0f}s — clean groundswell{note}"
    else:
        text = f"{period:.0f}s — long-period surge{note}"

    return Factor("sea_state", "Sea state", score, BASE_WEIGHTS["sea_state"], text)


def score_water_temp(snap: Snapshot) -> Factor:
    """Dungeness are a cold-water animal, but not an arbitrarily cold one.

    Through the Northern California shore season the water runs roughly 48-56
    degrees and crab feed well across that band. Hard upwelling drops it into
    the low forties and slows everything down; a warm late-summer lull pushes
    them off the beach into deeper water.
    """
    temp = snap.water_temp_f
    if temp is None:
        return _unavailable("water_temp", "Water temp", "No water temperature available.")

    score = _interp(
        temp,
        [(40, 35), (44, 60), (47, 84), (50, 99), (53, 100), (56, 95), (58, 82), (61, 62), (65, 40)],
    )

    if temp < 47:
        text = f"{temp:.0f}°F — cold upwelled water, expect a slower bite"
    elif temp <= 57:
        text = f"{temp:.0f}°F — right in the band crab feed best in"
    else:
        text = f"{temp:.0f}°F — warm; crab likely holding deeper"

    return Factor("water_temp", "Water temp", score, BASE_WEIGHTS["water_temp"], text)


def score_runoff(snap: Snapshot) -> Factor:
    """Freshwater plume from the nearest river.

    Crab will not sit in cold muddy fresh water. After a storm the Eel or the
    Klamath can shut the beaches either side of the mouth for days, and no
    marine forecast anywhere will tell you that.
    """
    spot = snap.spot
    if not spot.river_gauge or not spot.river_blowout_cfs:
        return _unavailable(
            "runoff", "River runoff", "No river close enough to matter at this spot."
        )
    if snap.river_discharge_cfs is None:
        return _unavailable("runoff", "River runoff", "River gauge unavailable.")

    ratio = snap.river_discharge_cfs / spot.river_blowout_cfs
    score = _interp(
        ratio,
        [(0, 100), (0.15, 100), (0.3, 90), (0.5, 74), (0.75, 54), (1.0, 34), (1.5, 15), (2.5, 5)],
    )

    flow = f"{snap.river_discharge_cfs:,.0f} cfs on the {spot.river_name}"
    if ratio < 0.3:
        text = f"{flow} — low and clear"
    elif ratio < 0.75:
        text = f"{flow} — running, some colour in the water"
    else:
        text = f"{flow} — blown out; the plume will push crab off this beach"

    return Factor("runoff", "River runoff", score, BASE_WEIGHTS["runoff"], text)


def score_light(snap: Snapshot) -> Factor:
    """Crab move shallow after dark. This is the least controversial factor in
    the whole model — the change of light at dusk is the single most reliable
    thing about shore crabbing."""
    phase = snap.light
    base = {"night": 100.0, "twilight": 94.0, "low_sun": 80.0, "day": 56.0}[phase]

    moon = snap.moon
    note = ""
    if phase in ("night", "twilight"):
        if moon.illumination < 0.3:
            base = _clamp(base + 4)
            note = f", dark {moon.phase_name.lower()}"
        elif moon.illumination > 0.85:
            base = _clamp(base - 5)
            note = f", bright {moon.phase_name.lower()}"

    text = {
        "night": "After dark — prime time",
        "twilight": "Twilight — the change of light is the best hour of the day",
        "low_sun": "Low sun — worth fishing into the dark",
        "day": "Full daylight — crab hold deeper",
    }[phase] + note

    return Factor("light", "Light & moon", base, BASE_WEIGHTS["light"], text)


def score_weather(snap: Snapshot) -> Factor:
    """Weather barely moves crab. It moves whether you last four hours on a
    beach at night, which comes to the same thing."""
    if snap.precipitation_in is None and snap.air_temp_f is None:
        return _unavailable("weather", "Weather", "No weather forecast available.")

    score = 100.0
    bits = []

    if snap.precipitation_in is not None:
        score = _interp(
            snap.precipitation_in,
            [(0, 100), (0.01, 92), (0.05, 76), (0.12, 58), (0.25, 36), (0.5, 18)],
        )
        if snap.precipitation_in >= 0.01:
            bits.append(f"{snap.precipitation_in:.2f} in/hr rain")
        else:
            bits.append("dry")

    if snap.air_temp_f is not None:
        bits.append(f"{snap.air_temp_f:.0f}°F")
        if snap.air_temp_f < 38:
            score = _clamp(score - 15)

    if snap.visibility_mi is not None and snap.visibility_mi < 0.5:
        score = _clamp(score - 20)
        bits.append("thick fog — you will not see a set coming")

    return Factor("weather", "Weather", score, BASE_WEIGHTS["weather"], ", ".join(bits))


def score_pressure(snap: Snapshot) -> Factor:
    """A falling barometer means a front is coming. The window in front of it
    is often good and the hours behind it usually are not. Small weight: this
    is the softest signal in the model and it is here because people watch it."""
    tendency = snap.pressure_tendency_hpa
    if tendency is None:
        if snap.pressure_hpa is None:
            return _unavailable("pressure", "Pressure", "No barometric data available.")
        return Factor(
            "pressure",
            "Pressure",
            88.0,
            BASE_WEIGHTS["pressure"],
            f"{snap.pressure_hpa:.0f} hPa, trend unknown",
        )

    score = _interp(tendency, [(-4, 70), (-2, 86), (-0.5, 96), (0.5, 92), (2, 86), (4, 78)])
    if tendency <= -1.5:
        text = f"Falling {abs(tendency):.1f} hPa — front inbound, fish the front edge of it"
    elif tendency >= 1.5:
        text = f"Rising {tendency:.1f} hPa — settling in behind a front"
    else:
        text = "Steady barometer"

    return Factor("pressure", "Pressure", score, BASE_WEIGHTS["pressure"], text)


ALL_FACTORS = (
    score_surf,
    score_tide,
    score_wind,
    score_sea_state,
    score_water_temp,
    score_runoff,
    score_light,
    score_weather,
    score_pressure,
)


# --- composite ---------------------------------------------------------------

VERDICT_BANDS = (
    (80, "prime", "Prime", "Drop everything and go."),
    (65, "good", "Good", "A solid session. Worth the drive."),
    (50, "fair", "Fair", "Fishable. You will probably catch something."),
    (35, "marginal", "Marginal", "Tough going. Go if you just want to be out there."),
    (20, "poor", "Poor", "Not worth the gas. Wait for a better window."),
    (0, "bad", "Don't go", "Nothing about this is working. Stay home."),
)


@dataclass
class Rating:
    """The full verdict for one spot at one instant."""

    spot_id: str
    when: datetime
    score: float
    raw_score: float
    verdict: str
    verdict_label: str
    verdict_advice: str
    safety: SafetyAssessment
    factors: list[Factor]
    limited_by_safety: bool
    coverage: float  # fraction of total weight backed by real data

    def to_dict(self) -> dict:
        return {
            "spot_id": self.spot_id,
            "time": self.when.isoformat(),
            "score": round(self.score, 1),
            "raw_score": round(self.raw_score, 1),
            "verdict": self.verdict,
            "verdict_label": self.verdict_label,
            "verdict_advice": self.verdict_advice,
            "limited_by_safety": self.limited_by_safety,
            "coverage": round(self.coverage, 3),
            "safety": self.safety.to_dict(),
            "factors": [f.to_dict() for f in self.factors],
        }

    @property
    def headline(self) -> str:
        best = [f for f in self.factors if f.available and f.score is not None]
        if not best:
            return self.verdict_advice
        best.sort(key=lambda f: f.score * f.weight, reverse=True)
        return best[0].summary


def verdict_for(score: float) -> tuple[str, str, str]:
    for threshold, key, label, advice in VERDICT_BANDS:
        if score >= threshold:
            return key, label, advice
    return VERDICT_BANDS[-1][1], VERDICT_BANDS[-1][2], VERDICT_BANDS[-1][3]


def rate(snap: Snapshot) -> Rating:
    """Score a snapshot: run every factor, combine, then apply the safety gate.

    Missing inputs do not score as average. Their weight is removed and the
    remainder renormalised, and the leftover share is reported as ``coverage``
    so the UI can say how much of the picture is actually backed by data.
    """
    factors = [scorer(snap) for scorer in ALL_FACTORS]

    usable = [f for f in factors if f.available and f.score is not None]
    total_weight = sum(f.weight for f in usable)

    if total_weight <= 0:
        safety = assess_safety(
            snap.spot, snap.effective_surf_ft, snap.swell_period_s, snap.tide
        )
        return Rating(
            spot_id=snap.spot.id,
            when=snap.when,
            score=0.0,
            raw_score=0.0,
            verdict="unknown",
            verdict_label="No data",
            verdict_advice="No usable observations for this spot right now.",
            safety=safety,
            factors=factors,
            limited_by_safety=False,
            coverage=0.0,
        )

    raw = sum(f.score * f.weight for f in usable) / total_weight

    safety = assess_safety(
        snap.spot, snap.effective_surf_ft, snap.swell_period_s, snap.tide
    )
    cap = SAFETY_SCORE_CAP[safety.level]
    score = min(raw, cap)
    limited = score < raw - 0.05

    key, label, advice = verdict_for(score)
    if limited:
        advice = f"{safety.advice} Conditions would otherwise rate {raw:.0f}/100."

    return Rating(
        spot_id=snap.spot.id,
        when=snap.when,
        score=score,
        raw_score=raw,
        verdict=key,
        verdict_label=label,
        verdict_advice=advice,
        safety=safety,
        factors=factors,
        limited_by_safety=limited,
        coverage=total_weight / sum(BASE_WEIGHTS.values()),
    )


# --- fishing windows ---------------------------------------------------------


@dataclass
class Window:
    """A run of consecutive hours worth fishing."""

    spot_id: str
    start: datetime
    end: datetime
    peak_time: datetime
    peak_score: float
    mean_score: float
    safety_level: str
    summary: str

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600

    def to_dict(self) -> dict:
        return {
            "spot_id": self.spot_id,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "peak_time": self.peak_time.isoformat(),
            "peak_score": round(self.peak_score, 1),
            "mean_score": round(self.mean_score, 1),
            "hours": round(self.hours, 1),
            "safety_level": self.safety_level,
            "summary": self.summary,
        }


def _window_from_block(block: list[Rating]) -> Window:
    peak = max(block, key=lambda r: r.score)
    worst = max(block, key=lambda r: SAFETY_ORDER.index(r.safety.level))
    # Each rating stands for the hour it starts, so the window runs to the end
    # of the last one. Without this a single good hour would render as
    # "12 PM to 12 PM" and every window would read an hour short.
    return Window(
        spot_id=peak.spot_id,
        start=block[0].when,
        end=block[-1].when + timedelta(hours=1),
        peak_time=peak.when,
        peak_score=peak.score,
        mean_score=sum(r.score for r in block) / len(block),
        safety_level=worst.safety.level,
        summary=peak.headline,
    )


def _split_into_sessions(run: list[Rating], max_hours: float) -> list[list[Rating]]:
    """Cut a long good spell into session-sized blocks.

    A three-day stretch of fishable weather is real, but "go any time between
    Friday 2 PM and Monday 1 PM" is not a plan. We repeatedly carve out the
    best contiguous block of at most ``max_hours`` and keep scanning what is
    left either side, so a long spell yields one recommendation per session
    rather than one shapeless blob.
    """
    span = max(1, int(max_hours))
    if len(run) <= span:
        return [run]

    best_start = max(
        range(len(run) - span + 1),
        key=lambda i: sum(r.score for r in run[i : i + span]),
    )
    best = run[best_start : best_start + span]

    blocks = [best]
    # Leave a gap either side so consecutive sessions do not abut and read as
    # one continuous window again.
    gap = 3
    left = run[: max(0, best_start - gap)]
    right = run[best_start + span + gap :]
    for remainder in (left, right):
        if len(remainder) >= 2:
            blocks.extend(_split_into_sessions(remainder, max_hours))
    return blocks


def find_windows(
    ratings: list[Rating],
    *,
    min_score: float = 55.0,
    max_safety: str = SAFETY_HIGH,
    min_hours: float = 1.0,
    max_hours: float = 8.0,
) -> list[Window]:
    """Group hourly ratings into contiguous fishable windows.

    ``max_safety`` is the worst safety level allowed inside a window. It
    defaults to excluding only "dangerous" and above, so a window is never a
    recommendation to go stand somewhere you should not be. ``max_hours`` caps
    a recommendation at the length of a realistic session.
    """
    max_index = SAFETY_ORDER.index(max_safety)
    windows: list[Window] = []
    run: list[Rating] = []

    def flush() -> None:
        if not run:
            return
        span_hours = (run[-1].when - run[0].when).total_seconds() / 3600 + 1
        if span_hours < min_hours:
            run.clear()
            return
        for block in _split_into_sessions(list(run), max_hours):
            if block:
                windows.append(_window_from_block(block))
        run.clear()

    previous: Rating | None = None
    for rating in sorted(ratings, key=lambda r: r.when):
        qualifies = (
            rating.score >= min_score
            and SAFETY_ORDER.index(rating.safety.level) < max_index
        )
        contiguous = (
            previous is not None
            and (rating.when - previous.when).total_seconds() <= 3900  # allow 1h + slack
        )
        if qualifies and (not run or contiguous):
            run.append(rating)
        elif qualifies:
            flush()
            run.append(rating)
        else:
            flush()
        previous = rating

    flush()
    windows.sort(key=lambda w: (-w.peak_score, w.start))
    return windows
