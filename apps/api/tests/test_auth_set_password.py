"""Set password (issue #1872): first password for passwordless users."""

import asyncio

from sqlalchemy import select

from src.db.session import SessionFactory
from src.models.audit import AuditLogEntry
from src.models.workspace import User
from src.settings import settings
from tests.conftest import (
    auth_headers,
    create_workspace,
    login,
    register_user,
    wait_for,
    ws_headers,
)


async def _null_password_hash(email: str) -> None:
    async with SessionFactory() as s:
        row = (await s.execute(select(User).where(User.email == email))).scalar_one()
        row.password_hash = None
        await s.commit()


async def _register_passwordless(client, email: str, *, second_session: bool = False):
    """Register, optionally open a second session, then drop the password hash.

    The registration (and second login) happen while a password exists, so
    both refresh tokens are live before the account becomes passwordless —
    the SSO-only state a provider sign-in produces.
    """
    tokens = await register_user(client, email)
    extra = await login(client, email) if second_session else None
    await _null_password_hash(email)
    return tokens, extra


async def _me(client, tokens: dict):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _password_set_rows() -> list[AuditLogEntry]:
    async with SessionFactory() as session:
        result = await session.execute(
            select(AuditLogEntry).where(AuditLogEntry.action == "user.password_set")
        )
        return list(result.scalars().all())


async def test_passwordless_user_sets_password_and_can_login(app_client):
    """AC-1: set without a current password, then sign in with it (only it)."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set1@example.com")

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 204, resp.text

    wrong = await client.post(
        "/api/v1/auth/login",
        json={"email": "set1@example.com", "password": "Wrongpass1!"},
    )
    assert wrong.status_code == 401, wrong.text
    good = await client.post(
        "/api/v1/auth/login",
        json={"email": "set1@example.com", "password": "Newpass123!"},
    )
    assert good.status_code == 200, good.text


async def test_successful_set_revokes_all_sessions(app_client):
    """AC-6: every pre-existing refresh session dies, current included."""
    client = app_client
    t1, t2 = await _register_passwordless(client, "set2@example.com", second_session=True)

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=auth_headers(t2),
    )
    assert resp.status_code == 204, resp.text

    for t in (t1, t2):
        r = await client.post("/api/v1/auth/refresh", json={"refresh_token": t["refresh_token"]})
        assert r.status_code == 401, r.text


async def test_user_with_password_refused_409_and_session_untouched(app_client):
    """AC-2: already-has-a-password -> 409, nothing changes, session alive."""
    client = app_client
    tokens = await register_user(client, "set3@example.com")

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Attempted1!"},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "password_already_set", resp.text

    # No session revoked by the refusal.
    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 200, refreshed.text

    # The original password still works; the attempted one does not.
    good = await client.post(
        "/api/v1/auth/login",
        json={"email": "set3@example.com", "password": "Password123!"},
    )
    assert good.status_code == 200, good.text
    bad = await client.post(
        "/api/v1/auth/login",
        json={"email": "set3@example.com", "password": "Attempted1!"},
    )
    assert bad.status_code == 401, bad.text


async def test_set_password_requires_a_session(app_client):
    """AC-3: no credentials -> 401, API key -> 403; key /me hides password_set."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set4@example.com")

    resp = await client.post("/api/v1/auth/set-password", json={"new_password": "Newpass123!"})
    assert resp.status_code == 401, resp.text

    ws = await create_workspace(client, tokens)
    key_resp = await client.post(
        "/api/v1/api-keys",
        json={"name": "k", "permissions": []},
        headers=ws_headers(tokens, ws["id"]),
    )
    assert key_resp.status_code == 201, key_resp.text
    key = key_resp.json()["key"]
    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "api_key_not_allowed", resp.text

    # F2: like is_superuser, password_set is a session-principal field only.
    me_key = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {key}"})
    assert me_key.status_code == 200, me_key.text
    assert "password_set" not in me_key.json(), me_key.text

    # Neither refusal set a password.
    assert (await _me(client, tokens))["password_set"] is False


async def test_disabled_password_login_refuses_and_session_still_valid(app_client, monkeypatch):
    """AC-4 (incl. F4): disabled -> 403; the refusal writes/revokes nothing,
    so the existing session still refreshes (provider sign-in continuity)."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set5@example.com")

    monkeypatch.setattr(settings, "auth_password_enabled", False)
    try:
        resp = await client.post(
            "/api/v1/auth/set-password",
            json={"new_password": "Newpass123!"},
            headers=auth_headers(tokens),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "password_login_disabled", resp.text
        assert resp.json()["detail"] == "password login is disabled", resp.text
    finally:
        monkeypatch.setattr(settings, "auth_password_enabled", True)

    # F4 continuity: the pre-existing refresh session survived the refusal.
    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 200, refreshed.text

    # And no password was set. (Refresh rotates the session, so /me rides
    # the refreshed access token, not the pre-refresh one.)
    assert (await _me(client, refreshed.json()))["password_set"] is False


async def test_policy_violating_password_refused(app_client):
    """AC-5: the existing 8..72 policy, no new policy; still passwordless."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set6@example.com")

    for bad in ("Short1!", "x" * 73):
        resp = await client.post(
            "/api/v1/auth/set-password",
            json={"new_password": bad},
            headers=auth_headers(tokens),
        )
        assert resp.status_code == 422, resp.text

    assert (await _me(client, tokens))["password_set"] is False


async def test_successful_set_writes_one_audit_row(app_client):
    """AC-7: exactly one user.password_set, actor=self; refusals write none."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set7@example.com")
    user_id = (await _me(client, tokens))["id"]

    # A refused attempt first (policy): must not write the audit event.
    refused = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Short1!"},
        headers=auth_headers(tokens),
    )
    assert refused.status_code == 422, refused.text

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 204, resp.text

    async def recorded() -> bool:
        return len(await _password_set_rows()) == 1

    assert await wait_for(recorded)
    rows = await _password_set_rows()
    assert [row.actor_user_id for row in rows] == [user_id]

    # A retry from a fresh sign-in meets the already-set refusal and
    # writes no second row. (The pre-set access token is session-bound
    # and already dead, so the retry signs in with the new password.)
    fresh_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "set7@example.com", "password": "Newpass123!"},
    )
    assert fresh_login.status_code == 200, fresh_login.text
    retry = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Otherpass1!"},
        headers=auth_headers(fresh_login.json()),
    )
    assert retry.status_code == 409, retry.text
    await asyncio.sleep(0.5)
    assert len(await _password_set_rows()) == 1


async def test_exhausted_limiter_throttles_before_write(app_client, monkeypatch):
    """AC-8: the shared (IP, email) budget exhausted -> 429, no password set."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set8@example.com")

    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 2)
    for _ in range(2):
        bad = await client.post(
            "/api/v1/auth/login",
            json={"email": "set8@example.com", "password": "Wrongpass1!"},
        )
        assert bad.status_code == 401, bad.text

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 429, resp.text
    assert (await _me(client, tokens))["password_set"] is False


async def test_me_reports_password_set_before_and_after(app_client):
    """AC-9: /me password_set false before the set, true after (additive)."""
    client = app_client
    tokens, _ = await _register_passwordless(client, "set9@example.com")

    before = await _me(client, tokens)
    assert before["password_set"] is False
    assert before["email"] == "set9@example.com"

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 204, resp.text

    new_tokens = await client.post(
        "/api/v1/auth/login",
        json={"email": "set9@example.com", "password": "Newpass123!"},
    )
    assert new_tokens.status_code == 200, new_tokens.text
    after = await _me(client, new_tokens.json())
    assert after["password_set"] is True


async def test_two_factor_user_needs_code(app_client):
    """AC-11: passwordless + TOTP on: no code -> 400, wrong -> 400, backup -> 204."""
    from src.core.security.totp import current_code, secret_from_base32

    client = app_client
    tokens = await register_user(client, "set10@example.com")
    headers = auth_headers(tokens)
    setup = await client.post("/api/v1/auth/2fa/setup", headers=headers)
    assert setup.status_code == 200, setup.text
    b32 = setup.json()["otpauth_uri"].split("secret=")[1].split("&")[0]
    code = current_code(secret_from_base32(b32))
    enabled = await client.post(
        "/api/v1/auth/2fa/enable",
        json={"setup_token": setup.json()["setup_token"], "code": code},
        headers=headers,
    )
    assert enabled.status_code == 200, enabled.text
    backup = enabled.json()["backup_codes"][0]

    await _null_password_hash("set10@example.com")

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!"},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "two_factor_code_required", resp.text

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!", "code": "000000"},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "two_factor_code_invalid", resp.text

    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Newpass123!", "code": backup},
        headers=headers,
    )
    assert resp.status_code == 204, resp.text


async def test_already_set_refusal_does_not_consume_totp_code(app_client):
    """R1 (review 6324158581): a refused already-set attempt must not burn a
    valid single-use backup code — the same code still works afterwards."""
    from src.core.security.totp import current_code, secret_from_base32

    client = app_client
    tokens = await register_user(client, "set11@example.com")
    headers = auth_headers(tokens)
    setup = await client.post("/api/v1/auth/2fa/setup", headers=headers)
    assert setup.status_code == 200, setup.text
    b32 = setup.json()["otpauth_uri"].split("secret=")[1].split("&")[0]
    code = current_code(secret_from_base32(b32))
    enabled = await client.post(
        "/api/v1/auth/2fa/enable",
        json={"setup_token": setup.json()["setup_token"], "code": code},
        headers=headers,
    )
    assert enabled.status_code == 200, enabled.text
    backup = enabled.json()["backup_codes"][0]

    # Password already set: valid backup code -> 409, and the code survives.
    resp = await client.post(
        "/api/v1/auth/set-password",
        json={"new_password": "Attempted1!", "code": backup},
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "password_already_set", resp.text

    # The same single-use code still works on change-password.
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "Password123!",
            "new_password": "Newpass123!",
            "code": backup,
        },
        headers=headers,
    )
    assert resp.status_code == 204, resp.text
