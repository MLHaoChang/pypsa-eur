"""Mounted Library region routes expose the native producer to signed-in users."""

import json

from fastapi.testclient import TestClient

from main import app
from services.library.regional_values import by_region


def test_mounted_regions_matches_native_catalogue(client):
    response = client.get("/api/library/regions/onwind")
    assert response.status_code == 200
    assert response.json() == json.loads(
        json.dumps(by_region("onwind"), allow_nan=False)
    )


def test_mounted_regions_refuses_unknown_names_without_echoing(client):
    assert TestClient(app).get("/api/library/regions/onwind").status_code == 401
    for name in ("ordinary-unknown", "x" * 10000):
        response = client.get(f"/api/library/regions/{name}")
        assert response.status_code == 404
        assert response.json() == {"detail": "Technology not found."}
    response = client.get("/api/library/regions/not%2Fhere")
    assert response.status_code == 404
    assert "not/here" not in response.text
