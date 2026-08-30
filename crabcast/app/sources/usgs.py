"""USGS river discharge — the freshwater story.

After a real storm the Eel, the Klamath or the Russian dump enough cold muddy
fresh water onto the coast to push crab out and turn the surf line to chocolate
milk. The forecast models know nothing about this, so a river gauge is the only
way to see it coming. Discharge is a good proxy: when a river is running many
times its baseflow, the beaches either side of the mouth are done for a few days.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..cache import CACHE
from ..http import UpstreamError, fetch_json

INSTANTANEOUS_URL = "https://waterservices.usgs.gov/nwis/iv/"
DISCHARGE_PARAM = "00060"   # streamflow, cubic feet per second
TURBIDITY_PARAM = "63680"   # turbidity, FNU — only some gauges carry it

RIVER_TTL_SECONDS = 1800


@dataclass
class RiverReading:
    site_id: str
    site_name: str | None = None
    discharge_cfs: float | None = None
    turbidity_fnu: float | None = None
    observed_at: datetime | None = None

    def to_dict(self) -> dict:
        return {
            "site_id": self.site_id,
            "site_name": self.site_name,
            "discharge_cfs": (
                round(self.discharge_cfs) if self.discharge_cfs is not None else None
            ),
            "turbidity_fnu": (
                round(self.turbidity_fnu, 1) if self.turbidity_fnu is not None else None
            ),
            "observed_at": self.observed_at.isoformat() if self.observed_at else None,
        }


def parse_instantaneous(site_id: str, payload: dict) -> RiverReading:
    """Parse the NWIS instantaneous-values JSON.

    USGS marks missing readings with the sentinel -999999 rather than omitting
    them, so those are dropped explicitly.
    """
    reading = RiverReading(site_id=site_id)

    series_list = (payload.get("value") or {}).get("timeSeries") or []
    if not series_list:
        raise UpstreamError(f"usgs:{site_id}", "no time series in response")

    for series in series_list:
        codes = (series.get("variable") or {}).get("variableCode") or []
        code = codes[0].get("value") if codes else None

        site_info = series.get("sourceInfo") or {}
        if reading.site_name is None:
            reading.site_name = site_info.get("siteName")

        blocks = series.get("values") or []
        rows = blocks[0].get("value") if blocks else None
        if not rows:
            continue

        latest = rows[-1]
        try:
            value = float(latest["value"])
        except (KeyError, TypeError, ValueError):
            continue
        if value <= -999998:  # USGS "no data" sentinel
            continue

        stamp = latest.get("dateTime")
        when = None
        if stamp:
            try:
                when = datetime.fromisoformat(stamp)
            except ValueError:
                when = None

        if code == DISCHARGE_PARAM:
            reading.discharge_cfs = value
            reading.observed_at = when or reading.observed_at
        elif code == TURBIDITY_PARAM:
            reading.turbidity_fnu = value
            reading.observed_at = reading.observed_at or when

    return reading


async def _fetch_reading(site_id: str) -> RiverReading:
    payload = await fetch_json(
        f"usgs:{site_id}",
        INSTANTANEOUS_URL,
        params={
            "format": "json",
            "sites": site_id,
            "parameterCd": f"{DISCHARGE_PARAM},{TURBIDITY_PARAM}",
            "siteStatus": "active",
        },
    )
    return parse_instantaneous(site_id, payload)


async def get_river_reading(site_id: str) -> tuple[RiverReading, float]:
    return await CACHE.get_or_fetch(
        f"usgs:{site_id}", RIVER_TTL_SECONDS, lambda: _fetch_reading(site_id)
    )
