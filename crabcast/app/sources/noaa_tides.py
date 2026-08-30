"""NOAA CO-OPS tide predictions and station water temperature.

Tide is the factor a snarer actually plans around: everything else you react
to, but the tide you can look up a month ahead. We pull two products from the
same endpoint — the high/low events (what you put on the plan) and the hourly
curve (what the scoring engine integrates over) — plus station water
temperature where the station has a sensor.

Times are requested in ``lst_ldt``, the station's own local clock, which for
this whole coast is America/Los_Angeles.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..cache import CACHE
from ..http import UpstreamError, fetch_json

DATAGETTER_URL = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
APPLICATION = "crabcast"
PACIFIC = ZoneInfo("America/Los_Angeles")

PREDICTIONS_TTL_SECONDS = 6 * 3600  # predictions are fixed; refresh rarely
WATER_TEMP_TTL_SECONDS = 900

FLOOD = "flooding"
EBB = "ebbing"
SLACK = "slack"


@dataclass(frozen=True)
class TideEvent:
    """A predicted high or low."""

    time: datetime
    height_ft: float
    kind: str  # "H" or "L"

    def to_dict(self) -> dict:
        return {
            "time": self.time.isoformat(),
            "height_ft": round(self.height_ft, 2),
            "kind": self.kind,
        }


@dataclass(frozen=True)
class TidePoint:
    time: datetime
    height_ft: float


@dataclass(frozen=True)
class TideState:
    """What the tide is doing at one instant."""

    height_ft: float
    direction: str
    rate_ft_per_hr: float
    hours_to_next_high: float | None
    hours_to_next_low: float | None
    next_event: TideEvent | None
    previous_event: TideEvent | None
    cycle_range_ft: float | None  # exchange between the bracketing events

    def to_dict(self) -> dict:
        d = asdict(self)
        d["height_ft"] = round(self.height_ft, 2)
        d["rate_ft_per_hr"] = round(self.rate_ft_per_hr, 2)
        for key in ("hours_to_next_high", "hours_to_next_low"):
            if d[key] is not None:
                d[key] = round(d[key], 2)
        if self.cycle_range_ft is not None:
            d["cycle_range_ft"] = round(self.cycle_range_ft, 2)
        d["next_event"] = self.next_event.to_dict() if self.next_event else None
        d["previous_event"] = (
            self.previous_event.to_dict() if self.previous_event else None
        )
        return d


class TideSeries:
    """Predicted tide for one station over a window, queryable by instant."""

    def __init__(self, station_id: str, events: list[TideEvent], curve: list[TidePoint]):
        self.station_id = station_id
        self.events = sorted(events, key=lambda e: e.time)
        self.curve = sorted(curve, key=lambda p: p.time)
        self._curve_times = [p.time for p in self.curve]
        self._event_times = [e.time for e in self.events]

    # -- height ---------------------------------------------------------------

    def height_at(self, when: datetime) -> float:
        """Water level in feet above MLLW.

        Uses the hourly prediction curve when it covers the instant, and falls
        back to a cosine between the bracketing high and low. A tide between
        two turns is very close to half a cosine, so the fallback is good to a
        few hundredths of a foot — well inside what matters here.
        """
        if self.curve:
            idx = bisect.bisect_left(self._curve_times, when)
            if 0 < idx < len(self.curve):
                before, after = self.curve[idx - 1], self.curve[idx]
                span = (after.time - before.time).total_seconds()
                if span > 0:
                    frac = (when - before.time).total_seconds() / span
                    return before.height_ft + frac * (after.height_ft - before.height_ft)
            if idx == 0 and self.curve:
                return self.curve[0].height_ft
            if idx >= len(self.curve) and self.curve:
                return self.curve[-1].height_ft

        prev_event, next_event = self._bracketing_events(when)
        if prev_event is None or next_event is None:
            if self.events:
                return self.events[0].height_ft
            raise UpstreamError(f"coops:{self.station_id}", "no tide data available")
        span = (next_event.time - prev_event.time).total_seconds()
        if span <= 0:
            return prev_event.height_ft
        frac = (when - prev_event.time).total_seconds() / span
        mid = (prev_event.height_ft + next_event.height_ft) / 2
        amp = (prev_event.height_ft - next_event.height_ft) / 2
        return mid + amp * math.cos(math.pi * frac)

    def _bracketing_events(self, when: datetime):
        idx = bisect.bisect_left(self._event_times, when)
        prev_event = self.events[idx - 1] if idx > 0 else None
        next_event = self.events[idx] if idx < len(self.events) else None
        return prev_event, next_event

    # -- state ----------------------------------------------------------------

    def state_at(self, when: datetime) -> TideState:
        height = self.height_at(when)

        # Central difference over 30 minutes: enough to see the direction and
        # the strength of the push without amplifying interpolation noise.
        step = timedelta(minutes=15)
        rate = (self.height_at(when + step) - self.height_at(when - step)) * 2.0

        if rate > 0.25:
            direction = FLOOD
        elif rate < -0.25:
            direction = EBB
        else:
            direction = SLACK

        prev_event, next_event = self._bracketing_events(when)

        next_high = next((e for e in self.events if e.time > when and e.kind == "H"), None)
        next_low = next((e for e in self.events if e.time > when and e.kind == "L"), None)

        cycle_range = None
        if prev_event and next_event:
            cycle_range = abs(next_event.height_ft - prev_event.height_ft)

        return TideState(
            height_ft=height,
            direction=direction,
            rate_ft_per_hr=rate,
            hours_to_next_high=(
                (next_high.time - when).total_seconds() / 3600 if next_high else None
            ),
            hours_to_next_low=(
                (next_low.time - when).total_seconds() / 3600 if next_low else None
            ),
            next_event=next_event,
            previous_event=prev_event,
            cycle_range_ft=cycle_range,
        )

    def events_between(self, start: datetime, end: datetime) -> list[TideEvent]:
        return [e for e in self.events if start <= e.time <= end]


# --- parsing -----------------------------------------------------------------


def _parse_local(stamp: str) -> datetime:
    """CO-OPS returns ``YYYY-MM-DD HH:MM`` in station local time."""
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=PACIFIC)


def _check_error(payload: dict, station_id: str) -> None:
    if isinstance(payload, dict) and "error" in payload:
        message = payload["error"].get("message", "unknown error")
        raise UpstreamError(f"coops:{station_id}", message.strip())


def parse_hilo(station_id: str, payload: dict) -> list[TideEvent]:
    _check_error(payload, station_id)
    events = []
    for row in payload.get("predictions", []):
        try:
            events.append(
                TideEvent(
                    time=_parse_local(row["t"]),
                    height_ft=float(row["v"]),
                    kind=row.get("type", "H").strip().upper(),
                )
            )
        except (KeyError, ValueError):
            continue
    if not events:
        raise UpstreamError(f"coops:{station_id}", "no high/low predictions returned")
    return events


def parse_curve(station_id: str, payload: dict) -> list[TidePoint]:
    _check_error(payload, station_id)
    points = []
    for row in payload.get("predictions", []):
        try:
            points.append(
                TidePoint(time=_parse_local(row["t"]), height_ft=float(row["v"]))
            )
        except (KeyError, ValueError):
            continue
    return points


def parse_water_temp(station_id: str, payload: dict) -> float | None:
    _check_error(payload, station_id)
    rows = payload.get("data") or []
    for row in reversed(rows):
        try:
            return float(row["v"])
        except (KeyError, ValueError, TypeError):
            continue
    return None


# --- fetching ----------------------------------------------------------------


def _common_params(station_id: str) -> dict:
    return {
        "application": APPLICATION,
        "station": station_id,
        "time_zone": "lst_ldt",
        "units": "english",
        "format": "json",
    }


async def _fetch_series(station_id: str, start: date, days: int) -> TideSeries:
    end = start + timedelta(days=days)
    window = {
        "begin_date": start.strftime("%Y%m%d"),
        "end_date": end.strftime("%Y%m%d"),
        "product": "predictions",
        "datum": "MLLW",
    }

    hilo_payload = await fetch_json(
        f"coops:{station_id}:hilo",
        DATAGETTER_URL,
        params={**_common_params(station_id), **window, "interval": "hilo"},
    )
    events = parse_hilo(station_id, hilo_payload)

    # The hourly curve is a nicety: if it fails we can still interpolate the
    # highs and lows, so never let it take the whole request down.
    curve: list[TidePoint] = []
    try:
        curve_payload = await fetch_json(
            f"coops:{station_id}:curve",
            DATAGETTER_URL,
            params={**_common_params(station_id), **window, "interval": "h"},
            attempts=1,
        )
        curve = parse_curve(station_id, curve_payload)
    except Exception:
        curve = []

    return TideSeries(station_id, events, curve)


async def get_tide_series(
    station_id: str, start: date | None = None, days: int = 7
) -> tuple[TideSeries, float]:
    """Tide predictions for a station, starting a day early so that a lookup
    just after midnight still has the previous high or low to interpolate from.
    """
    start = start or (datetime.now(PACIFIC).date() - timedelta(days=1))
    key = f"coops:{station_id}:{start.isoformat()}:{days}"
    return await CACHE.get_or_fetch(
        key, PREDICTIONS_TTL_SECONDS, lambda: _fetch_series(station_id, start, days)
    )


async def _fetch_water_temp(station_id: str) -> float | None:
    payload = await fetch_json(
        f"coops:{station_id}:wtemp",
        DATAGETTER_URL,
        params={
            **_common_params(station_id),
            "product": "water_temperature",
            "date": "latest",
        },
        attempts=2,
    )
    return parse_water_temp(station_id, payload)


async def get_water_temp_f(station_id: str) -> tuple[float | None, float]:
    """Latest station water temperature in Fahrenheit.

    Not every tide station has a temperature sensor; returns None when the
    station does not report one, and the caller falls back to the buoy.
    """
    return await CACHE.get_or_fetch(
        f"coops:{station_id}:wtemp",
        WATER_TEMP_TTL_SECONDS,
        lambda: _fetch_water_temp(station_id),
    )
