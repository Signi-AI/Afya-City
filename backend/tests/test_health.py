from fastapi.testclient import TestClient

from app.api.v1 import health as health_module
from app.main import app
from app.services.report_types import report_type_registry

client = TestClient(app)


def test_read_root_returns_metadata() -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "AfyaCity AI API"
    assert body["health"] == "/api/v1/health"
    assert body["docs"] == "/docs"
    assert isinstance(body["version"], str) and body["version"]


def test_health_ok(monkeypatch) -> None:
    monkeypatch.setattr(health_module, "check_database_health", lambda: True)
    monkeypatch.setattr(health_module, "check_redis_health", lambda _url: True)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["redis"] == "ok"
    assert body["llm_provider"] == "mock"
    assert body["llm_model"] == "gpt-6"
    assert body["active_report_types"] == ["amr_culture"]


def test_health_degraded_returns_503(monkeypatch) -> None:
    monkeypatch.setattr(health_module, "check_database_health", lambda: False)
    monkeypatch.setattr(health_module, "check_redis_health", lambda _url: True)

    response = client.get("/api/v1/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "error"
    assert body["redis"] == "ok"


def test_report_type_registry_defaults() -> None:
    assert report_type_registry.get_active_report_types() == ["amr_culture"]
    cholera = report_type_registry.get("cholera_outbreak")
    assert cholera is not None
    assert cholera.enabled is False
