import datetime as dt

from fastapi.testclient import TestClient

from telemetry_api.app import app

client = TestClient(app)


def test_healthz():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == "ok"


def test_index_served():
    r = client.get("/")
    assert r.status_code == 200
    assert "Telemetry Dashboard" in r.text


def test_latest_requires_db(monkeypatch):
    # Without DB_HOST the endpoint must fail loudly, not silently return data.
    monkeypatch.delenv("DB_HOST", raising=False)
    import pytest
    with pytest.raises(RuntimeError, match="DB_HOST"):
        client.get("/api/latest")


def test_history_validation():
    # hours must stay within 1..720
    r = client.get("/api/history", params={"sensor_id": "s1", "metric": "temp", "hours": 0})
    assert r.status_code == 422
    r = client.get("/api/history", params={"sensor_id": "s1", "metric": "temp", "hours": 9999})
    assert r.status_code == 422
