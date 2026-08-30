"""End-to-end API tests, driven through the offline data sources."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(demo_env):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def test_health_reports_demo_mode(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["demo"] is True


def test_spots_endpoint_lists_the_coast_north_to_south(client):
    body = client.get("/api/spots").json()
    assert body["count"] == len(body["spots"]) > 15
    latitudes = [s["lat"] for s in body["spots"]]
    assert latitudes == sorted(latitudes, reverse=True)


def test_conditions_returns_a_complete_payload(client):
    body = client.get("/api/conditions/doran-beach-bodega?days=2").json()

    assert body["spot"]["id"] == "doran-beach-bodega"
    assert body["demo"] is True
    assert 0 <= body["current"]["score"] <= 100
    assert body["current"]["safety"]["level"] in {"low", "moderate", "high", "extreme"}
    assert body["hourly"], "expected an hourly outlook"
    assert body["tides"]["events"], "expected tide predictions"
    assert body["sun_days"], "expected per-day sun times for the charts"
    assert body["regulations"]["zone"]["number"] == 3
    assert body["moon"]["phase"]


def test_every_factor_carries_a_human_explanation(client):
    body = client.get("/api/conditions/humboldt-north-jetty?days=1").json()
    for factor in body["current"]["factors"]:
        assert factor["summary"].strip(), factor["key"]
        assert 0 <= factor["weight"] <= 1
        if factor["available"]:
            assert 0 <= factor["score"] <= 100


def test_hourly_scores_never_exceed_their_safety_cap(client):
    """The gate has to hold across the whole forecast, not just the current hour."""
    caps = {"low": 100.0, "moderate": 88.0, "high": 38.0, "extreme": 12.0}
    for spot_id in ("salt-point", "ocean-beach-sf", "bodega-head"):
        body = client.get(f"/api/conditions/{spot_id}?days=3").json()
        for hour in body["hourly"]:
            assert hour["score"] <= caps[hour["safety"]["level"]] + 1e-6, (spot_id, hour["time"])


def test_windows_are_never_recommended_in_dangerous_hours(client):
    for spot_id in ("salt-point", "goat-rock-jenner", "bodega-head"):
        body = client.get(f"/api/conditions/{spot_id}?days=4").json()
        for window in body["windows"]:
            assert window["safety_level"] in {"low", "moderate"}, spot_id


def test_windows_are_session_sized(client):
    body = client.get("/api/conditions/pacifica-pier?days=4").json()
    for window in body["windows"]:
        assert 0 < window["hours"] <= 8


def test_unknown_spot_is_a_404(client):
    response = client.get("/api/conditions/atlantis")
    assert response.status_code == 404
    assert "Unknown spot" in response.json()["detail"]


def test_days_parameter_is_validated(client):
    assert client.get("/api/conditions/salt-point?days=99").status_code == 422
    assert client.get("/api/conditions/salt-point?days=0").status_code == 422


def test_leaderboard_ranks_every_spot(client):
    body = client.get("/api/leaderboard?days=1&limit=50").json()

    assert body["count"] > 15
    scores = [r["rating"]["score"] for r in body["results"]]
    assert scores == sorted(scores, reverse=True)
    for entry in body["results"]:
        assert entry["headline"].strip()


def test_regulations_endpoint(client):
    body = client.get("/api/regulations/crescent-city-harbor").json()
    assert body["zone"]["number"] == 1
    assert "not authoritative" in body["verify"]


def test_model_endpoint_publishes_the_weights(client):
    body = client.get("/api/model").json()
    assert sum(body["weights"].values()) == pytest.approx(1.0)
    assert {level["level"] for level in body["safety_levels"]} == {
        "low", "moderate", "high", "extreme"
    }


def test_index_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Crabcast" in response.text


def test_static_assets_are_served(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
