"""Issue #1765: the service name in responses comes from APP_NAME."""

from __future__ import annotations

from src.settings import Settings, settings


async def test_service_name_defaults_to_app_name(app_client):
    for path in ("/", "/api/v1/healthz"):
        resp = await app_client.get(path)
        assert resp.json()["service"] == settings.app_name


async def test_app_name_env_changes_service_name(app_client, monkeypatch):
    monkeypatch.setenv("APP_NAME", "acme-api")
    monkeypatch.setattr(settings, "app_name", Settings().app_name)

    for path in ("/", "/api/v1/healthz"):
        resp = await app_client.get(path)
        assert resp.json()["service"] == "acme-api"


def test_blank_app_name_falls_back_to_default(monkeypatch):
    for blank in ("", "   "):
        monkeypatch.setenv("APP_NAME", blank)
        assert Settings().app_name == "sproutkit-api"
