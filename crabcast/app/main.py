"""Crabcast — crab snaring conditions for the Northern California coast.

A small FastAPI service that aggregates public NOAA, NDBC, USGS and Open-Meteo
data into a single question: is it worth going, and is it safe?

Run it with::

    uvicorn app.main:app --reload

or without any network at all::

    CRABCAST_DEMO=1 uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import regulations
from .cache import CACHE
from .conditions import PACIFIC, demo_mode, get_spot_conditions, rank_spots
from .http import close_client
from .scoring import BASE_WEIGHTS, SAFETY_LABELS, SAFETY_SCORE_CAP, VERDICT_BANDS
from .spots import BUOYS, TIDE_STATIONS, get_spot, spots_north_to_south

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("crabcast")

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("crabcast starting (demo mode: %s)", demo_mode())
    yield
    await close_client()


app = FastAPI(
    title="Crabcast",
    description=(
        "Crab snaring conditions for the Northern California coast, built on "
        "public NOAA, NDBC, USGS and Open-Meteo data."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "demo": demo_mode(),
        "time": datetime.now(PACIFIC).isoformat(),
        "cache": CACHE.stats(),
    }


@app.get("/api/spots")
async def list_spots() -> dict:
    """Every spot, ordered north to south down the coast."""
    return {
        "count": len(list(spots_north_to_south())),
        "spots": [s.to_dict() for s in spots_north_to_south()],
        "buoys": BUOYS,
        "tide_stations": TIDE_STATIONS,
    }


@app.get("/api/conditions/{spot_id}")
async def conditions(
    spot_id: str,
    days: int = Query(5, ge=1, le=7, description="Days of forecast to score"),
) -> JSONResponse:
    """Current conditions, hourly outlook, fishing windows and rules for a spot."""
    spot = get_spot(spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail=f"Unknown spot: {spot_id}")

    payload = await get_spot_conditions(spot, days=days)
    if "error" in payload:
        # Everything upstream is down. Say so honestly with the detail we have,
        # rather than rendering an empty page that looks like flat calm.
        return JSONResponse(status_code=503, content=payload)
    return JSONResponse(content=payload)


@app.get("/api/leaderboard")
async def leaderboard(
    days: int = Query(2, ge=1, le=5),
    limit: int = Query(25, ge=1, le=50),
) -> dict:
    """Every spot scored right now, best first — the "where should I go" view."""
    ranked = await rank_spots(list(spots_north_to_south()), days=days)
    return {
        "generated_at": datetime.now(PACIFIC).isoformat(),
        "demo": demo_mode(),
        "count": len(ranked),
        "results": ranked[:limit],
    }


@app.get("/api/regulations/{spot_id}")
async def spot_regulations(spot_id: str) -> dict:
    spot = get_spot(spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail=f"Unknown spot: {spot_id}")
    return regulations.regulations_for_spot(spot, datetime.now(PACIFIC).date())


@app.get("/api/model")
async def model_explanation() -> dict:
    """What the score is made of.

    Published as an endpoint because a score you cannot interrogate is worth
    nothing. Anyone using this should be able to see the weights and disagree
    with them.
    """
    return {
        "weights": BASE_WEIGHTS,
        "verdict_bands": [
            {"min_score": lo, "key": key, "label": label, "advice": advice}
            for lo, key, label, advice in VERDICT_BANDS
        ],
        "safety_levels": [
            {"level": level, "label": SAFETY_LABELS[level], "score_cap": cap}
            for level, cap in SAFETY_SCORE_CAP.items()
        ],
        "notes": (
            "Weights and curves encode conventional shore-crabbing practice for "
            "this coast. They are tuned by judgement, not fitted to catch data. "
            "Safety is a cap on the final score, not one factor among many."
        ),
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


if WEB_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
