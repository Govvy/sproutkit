"""Password checks run off the event loop and share one attempt budget."""

from __future__ import annotations

import asyncio
import threading
from collections import Counter

import pytest

from src.core.security.password import PasswordHasher
from tests.conftest import auth_headers, login, register_user

EMAIL = "hashing@example.com"
PASSWORD = "Password123!"


async def _login(client, password: str):
    return await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": password})


async def test_password_check_leaves_the_event_loop_free(app_client, monkeypatch):
    await register_user(app_client, EMAIL)
    entered, release = threading.Event(), threading.Event()
    verify = PasswordHasher.verify

    def slow_verify(password: str, password_hash: str) -> bool:
        entered.set()
        assert release.wait(5), "nothing else ran during the password check"
        return verify(password, password_hash)

    monkeypatch.setattr(PasswordHasher, "verify", staticmethod(slow_verify))
    pending = asyncio.create_task(_login(app_client, PASSWORD))
    assert await asyncio.to_thread(entered.wait, 5)
    assert (await app_client.get("/api/v1/healthz")).status_code == 200
    release.set()
    assert (await pending).status_code == 200


async def test_registration_hashes_in_a_thread(app_client, monkeypatch):
    threads = []
    hash_password = PasswordHasher.hash

    def recording_hash(password: str) -> str:
        threads.append(threading.current_thread())
        return hash_password(password)

    monkeypatch.setattr(PasswordHasher, "hash", staticmethod(recording_hash))
    await register_user(app_client, EMAIL)
    assert threads
    assert threading.main_thread() not in threads


async def test_logins_at_the_same_time_share_the_attempt_budget(app_client):
    await register_user(app_client, EMAIL)
    wrong = await asyncio.gather(*(_login(app_client, f"Wrong-{n}-pass!") for n in range(30)))
    assert Counter(r.status_code for r in wrong) == {401: 10, 429: 20}


async def test_right_password_over_budget_looks_like_a_wrong_one(app_client, monkeypatch):
    await register_user(app_client, EMAIL)
    entered, release = threading.Event(), threading.Event()
    verify = PasswordHasher.verify

    def verify_right_one_last(password: str, password_hash: str) -> bool:
        if password == PASSWORD:
            entered.set()
            release.wait(5)
        return verify(password, password_hash)

    monkeypatch.setattr(PasswordHasher, "verify", staticmethod(verify_right_one_last))
    right = asyncio.create_task(_login(app_client, PASSWORD))
    assert await asyncio.to_thread(entered.wait, 5)
    for n in range(10):
        assert (await _login(app_client, f"Wrong-{n}-pass!")).status_code == 401
    release.set()
    assert (await right).status_code == 429


@pytest.mark.parametrize("count", [15])
async def test_right_logins_at_the_same_time_all_succeed(app_client, count):
    await register_user(app_client, EMAIL)
    results = await asyncio.gather(*(_login(app_client, PASSWORD) for _ in range(count)))
    assert {r.status_code for r in results} == {200}


async def test_change_password_shares_the_attempt_budget(app_client):
    await register_user(app_client, EMAIL)
    headers = auth_headers(await login(app_client, EMAIL))
    results = await asyncio.gather(
        *(
            app_client.post(
                "/api/v1/auth/change-password",
                json={"current_password": f"Wrong-{n}-pass!", "new_password": "Another123!"},
                headers=headers,
            )
            for n in range(30)
        )
    )
    assert Counter(r.status_code for r in results) == {400: 10, 429: 20}
