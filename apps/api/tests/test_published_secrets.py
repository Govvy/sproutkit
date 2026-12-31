"""Startup check for secrets that are published in this repository."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI

from src import main
from src.settings import DEFAULT_FERNET_KEY, DEFAULT_SECRET_KEY, PUBLISHED_SECRETS, Settings

HELM_VALUES = Path(__file__).parents[3] / "infra/helm/sproutkit/values.yaml"


def _settings(environment: str = "production", **values) -> Settings:
    defaults = {"secret_key": "a-random-value", "fernet_keys": "another-random-value"}
    return Settings(_env_file=None, environment=environment, **{**defaults, **values})


@pytest.mark.parametrize("secret_key", [DEFAULT_SECRET_KEY, "change-me", "", "  "])
@pytest.mark.parametrize("environment", ["production", "staging"])
def test_published_secret_key_is_refused(environment, secret_key):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        _settings(environment, secret_key=secret_key).check_published_secrets()


@pytest.mark.parametrize("environment", ["development", "test"])
def test_default_secret_key_is_fine_locally(environment):
    _settings(environment, secret_key=DEFAULT_SECRET_KEY).check_published_secrets()


@pytest.mark.parametrize(
    ("fernet_keys", "version", "logged"),
    [
        (DEFAULT_FERNET_KEY, 1, True),
        ("change-me", 1, True),
        ("change-me,new-key", 1, True),
        ("change-me,new-key", 2, False),
        ("new-key", 1, False),
    ],
)
def test_published_fernet_key_is_logged(caplog, fernet_keys, version, logged):
    with caplog.at_level(logging.ERROR, logger="src.settings"):
        _settings(fernet_keys=fernet_keys, secret_encrypt_version=version).check_published_secrets()
    assert ("FERNET_KEYS" in caplog.text) is logged


def test_helm_placeholders_are_covered():
    values = yaml.safe_load(HELM_VALUES.read_text())
    assert {values["secretKey"], values["fernetKeys"]} <= PUBLISHED_SECRETS


async def test_api_does_not_start_with_a_published_secret_key(monkeypatch):
    monkeypatch.setattr(main, "settings", _settings(secret_key="change-me"))
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        async with main.lifespan(FastAPI()):
            pass
