"""Account linking: attach an OAuth identity to a signed-in user, list and
unlink. No network: provider exchanges are monkeypatched like test_oauth.py.

State entries carry the landed #1864 shape (nonce + browser_token); the
callback is sent the matching oauth_state cookie.
"""

import asyncio
import json
import os
import shutil
import tempfile
import threading
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import asyncpg
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.api.routes.oauth as oauth_routes
from src.core.cache import TtlCache
from src.db import embedded as embedded_mod
from src.db.base import Base
from src.db.embedded import _kill_postmaster, embedded_uri
from src.db.session import SessionFactory
from src.events.subjects import Subjects
from src.models.oauth import OAuthAccount
from src.models.workspace import User
from src.services import oauth as oauth_svc
from src.services.auth import AuthError, AuthService
from src.services.profiles import ProfileService
from src.settings import settings
from tests.bus_doubles import RecordingBus
from tests.conftest import auth_headers, create_workspace, register_user, wait_for
from tests.test_oauth import PROVIDERS, _mock_oauth

LINK = "/api/v1/auth/oauth"
_BROWSER_TOKEN = "browser-token-abc"
_NONCE = "nonce-abc"

OTHER_PROVIDER = {
    "id": "otheridp",
    "display_name": "Other IdP",
    "authorize_url": "https://other.example/authorize",
    "token_url": "https://other.example/token",
    "userinfo_url": "https://other.example/userinfo",
    "client_id": "cid",
    "client_secret": "csecret",
}


@pytest.fixture
def oauth_on(monkeypatch):
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(PROVIDERS))
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "auth_password_enabled", True)
    yield
    monkeypatch.setattr(settings, "oauth_providers", "")
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "auth_password_enabled", True)


async def _sign_up(client, email: str) -> tuple[dict, str]:
    """Register a password user; return (auth headers, user id)."""
    tokens = await register_user(client, email=email)
    headers = auth_headers(tokens)
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    return headers, me.json()["id"]


def csrf_headers(headers: dict) -> dict:
    """`require_csrf` guards the link-token mint: an allowed Origin plus the
    X-Requested-With header, which a cross-site form post cannot send."""
    return {
        **headers,
        "Origin": "http://localhost:5173",
        "X-Requested-With": "XMLHttpRequest",
    }


def _seed_state(
    state: str,
    *,
    link_user_id: str | None = None,
    provider: str = "testidp",
    browser_token: str = _BROWSER_TOKEN,
) -> None:
    """Write the state entry /authorize would have written (#1864 shape)."""
    from src.main import app as fastapi_app

    saved: dict = {
        "provider": provider,
        "redirect_uri": "http://test/cb",
        "code_verifier": "verifier-abc",
        "nonce": _NONCE,
        "browser_token": browser_token,
    }
    if link_user_id is not None:
        saved["link_user_id"] = link_user_id
    fastapi_app.state.container.cache.set(oauth_svc.STATE_TTL_HINT + state, saved)


async def _link(
    client,
    monkeypatch,
    state: str,
    *,
    sub: str,
    email: str,
    link_user_id: str,
    provider: str = "testidp",
) -> str:
    """Drive a full link round-trip and return the one-time code."""
    _mock_oauth(monkeypatch, sub=sub, email=email)
    _seed_state(state, link_user_id=link_user_id, provider=provider)
    monkeypatch.setattr(oauth_routes, "_redirect_uri", lambda req, pid: "http://test/cb")
    resp = await client.get(
        f"{LINK}/{provider}/callback?code=authcode&state={state}",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    assert location.startswith("http://localhost:5173/oauth/callback?code="), location
    return location.split("code=")[1]


async def _links_for(user_id: str) -> list[OAuthAccount]:
    async with SessionFactory() as s:
        stmt = select(OAuthAccount).where(OAuthAccount.user_id == user_id)
        return list((await s.execute(stmt)).scalars().all())


async def _user_count() -> int:
    async with SessionFactory() as s:
        return (await s.execute(select(func.count()).select_from(User))).scalar_one()


async def _insert_identity(user_id, *, provider="testidp", subject, email=None, created_at=None):
    async with SessionFactory() as s:
        row = OAuthAccount(user_id=user_id, provider=provider, subject=subject, email=email)
        if created_at is not None:
            row.created_at = created_at
        s.add(row)
        await s.commit()
        await s.refresh(row)
        return row.id


async def _set_password_hash(email: str, value) -> None:
    async with SessionFactory() as s:
        row = (await s.execute(select(User).where(User.email == email))).scalar_one()
        row.password_hash = value
        await s.commit()


def _redirect_error(resp) -> str:
    query = parse_qs(urlparse(resp.headers["location"]).query)
    return query["error"][0] if "error" in query else ""


def _assert_link_error_redirect(resp, error: str) -> None:
    """Link-mode failures land on the profile security page, allowlisted."""
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    prefix = f"{settings.frontend_url.rstrip('/')}/settings/profile/security?error="
    assert location.startswith(prefix), location
    assert _redirect_error(resp) == error
    assert error in oauth_routes.ALLOWED_OAUTH_ERRORS


# ---------------------------------------------------------------- AC-1


async def test_link_attaches_identity_and_mints_no_tokens(app_client, oauth_on, monkeypatch):
    headers, user_id = await _sign_up(app_client, "owner@example.com")

    code = await _link(
        app_client,
        monkeypatch,
        state="s1",
        sub="sub-owner",
        email="owner@example.com",
        link_user_id=user_id,
    )
    body = await app_client.post(f"{LINK}/token", json={"code": code})
    assert body.status_code == 200, body.text
    assert body.json() == {"linked": True, "provider": "testidp"}

    listed = await app_client.get(f"{LINK}/identities", headers=headers)
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["provider"] == "testidp"
    assert rows[0]["email"] == "owner@example.com"

    stored = await _links_for(user_id)
    assert len(stored) == 1
    assert stored[0].subject == "sub-owner"
    assert stored[0].email == "owner@example.com"


async def test_link_multiple_identities_no_second_user(app_client, oauth_on, monkeypatch):
    """AC-1: two accounts of one provider + one of another attach to one user."""
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([*PROVIDERS, OTHER_PROVIDER]))
    headers, user_id = await _sign_up(app_client, "multi@example.com")
    before = await _user_count()

    for state, sub, provider in (
        ("s1", "sub-a", "testidp"),
        ("s2", "sub-b", "testidp"),
        ("s3", "sub-c", "otheridp"),
    ):
        code = await _link(
            app_client,
            monkeypatch,
            state=state,
            sub=sub,
            email="multi@example.com",
            link_user_id=user_id,
            provider=provider,
        )
        body = await app_client.post(f"{LINK}/token", json={"code": code})
        assert body.json() == {"linked": True, "provider": provider}

    assert await _user_count() == before
    stored = await _links_for(user_id)
    assert {(r.provider, r.subject) for r in stored} == {
        ("testidp", "sub-a"),
        ("testidp", "sub-b"),
        ("otheridp", "sub-c"),
    }


async def test_link_email_matching_other_user_still_links_to_session_user(
    app_client, oauth_on, monkeypatch
):
    """Ordering pin vs #1863: the link branch is decided by the server-side
    link_user_id alone, before upsert_oauth_user. A provider email matching a
    DIFFERENT existing user (and an unverified claim, as mocked here) must
    still attach to the session user, never to the email-matched account."""
    _, other_id = await _sign_up(app_client, "other@example.com")
    headers, user_id = await _sign_up(app_client, "session@example.com")
    before = await _user_count()

    code = await _link(
        app_client,
        monkeypatch,
        state="s-bypass",
        sub="sub-bypass",
        email="other@example.com",
        link_user_id=user_id,
    )
    body = await app_client.post(f"{LINK}/token", json={"code": code})
    assert body.json() == {"linked": True, "provider": "testidp"}
    assert await _user_count() == before
    assert [r.subject for r in await _links_for(user_id)] == ["sub-bypass"]
    assert await _links_for(other_id) == []


# ---------------------------------------------------------------- AC-4


async def test_relink_own_identity_idempotent(app_client, oauth_on, monkeypatch):
    headers, user_id = await _sign_up(app_client, "again@example.com")
    for state in ("s1", "s2"):
        code = await _link(
            app_client,
            monkeypatch,
            state=state,
            sub="sub-again",
            email="again@example.com",
            link_user_id=user_id,
        )
        await app_client.post(f"{LINK}/token", json={"code": code})
    assert len(await _links_for(user_id)) == 1


async def test_identity_owned_by_another_user_is_not_stolen(app_client, oauth_on, monkeypatch):
    _, owner_id = await _sign_up(app_client, "first@example.com")
    code = await _link(
        app_client,
        monkeypatch,
        state="s-owner",
        sub="sub-1",
        email="first@example.com",
        link_user_id=owner_id,
    )
    await app_client.post(f"{LINK}/token", json={"code": code})

    _, victim_id = await _sign_up(app_client, "victim@example.com")
    _mock_oauth(monkeypatch, sub="sub-1", email="first@example.com")
    _seed_state("s-steal", link_user_id=victim_id)
    monkeypatch.setattr(oauth_routes, "_redirect_uri", lambda req, pid: "http://test/cb")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-steal",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert resp.status_code == 302
    assert "code=" not in resp.headers["location"]
    _assert_link_error_redirect(resp, "this sign-in is already linked to another account")
    owner_links = await _links_for(owner_id)
    assert len(owner_links) == 1 and owner_links[0].subject == "sub-1"
    assert await _links_for(victim_id) == []


# ------------------------------------------------------- F2 callback funnel


def _mock_any_verifier(monkeypatch, *, sub, email):
    """Like _mock_oauth but accepts the real PKCE verifier /authorize minted."""

    async def fake_discovery(provider, cache):
        return {
            "authorization_endpoint": provider.authorize_url,
            "token_endpoint": provider.token_url,
            "userinfo_endpoint": provider.userinfo_url,
        }

    async def fake_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        return {"access_token": "at", "id_token": None}

    async def fake_userinfo(provider, doc, access_token):
        return {"sub": sub, "email": email, "name": "Sso User"}

    monkeypatch.setattr(oauth_svc, "_discovery", fake_discovery)
    monkeypatch.setattr(oauth_routes, "exchange_code", fake_exchange)
    monkeypatch.setattr(oauth_routes, "fetch_userinfo", fake_userinfo)


async def _authorize_link(app_client, headers):
    """Mint + authorize for real; return (state, browser_token cookie value)."""
    mint = await app_client.post(f"{LINK}/identities/link-token", headers=csrf_headers(headers))
    assert mint.status_code == 201, mint.text
    resp = await app_client.get(
        f"{LINK}/testidp/authorize?link={mint.json()['link_token']}", follow_redirects=False
    )
    assert resp.status_code == 302, resp.text
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    cookie_raw = resp.headers.get("set-cookie", "")
    assert "oauth_state=" in cookie_raw, cookie_raw
    browser_token = cookie_raw.split("oauth_state=")[1].split(";")[0]
    return state, browser_token


async def test_link_callback_deleted_user_generic_failure_one_charge(
    app_client, oauth_on, monkeypatch
):
    """F2: link target deleted between authorize and callback -> generic
    redirect, no link, no new user, exactly one limiter.fail() charge."""
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 2)
    headers, user_id = await _sign_up(app_client, "gone-mid-flow@example.com")
    _mock_any_verifier(monkeypatch, sub="sub-gone", email="gone-mid-flow@example.com")
    state, browser_token = await _authorize_link(app_client, headers)

    async with SessionFactory() as s:
        user = await s.get(User, user_id)
        await s.delete(user)
        await s.commit()
    before = await _user_count()

    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state={state}",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={browser_token}"},
    )
    assert resp.status_code == 302, resp.text
    _assert_link_error_redirect(resp, "sign-in failed")
    assert "code=" not in resp.headers["location"]
    assert await _user_count() == before
    async with SessionFactory() as s:
        rows = (await s.execute(select(OAuthAccount))).scalars().all()
    assert rows == []

    # Exactly one charge: budget 2 -> one bogus failure still redirects,
    # the next is 429. A double charge above would 429 the first bogus.
    for expected in (302, 429):
        bogus = await app_client.get(
            f"{LINK}/testidp/callback?code=x&state=bogus", follow_redirects=False
        )
        assert bogus.status_code == expected, bogus.text


async def test_link_callback_inactive_user_generic_failure(app_client, oauth_on, monkeypatch):
    """F2: link target deactivated between authorize and callback -> generic."""
    headers, user_id = await _sign_up(app_client, "inactive-mid@example.com")
    _mock_any_verifier(monkeypatch, sub="sub-inact", email="inactive-mid@example.com")
    state, browser_token = await _authorize_link(app_client, headers)

    async with SessionFactory() as s:
        user = await s.get(User, user_id)
        user.is_active = False
        await s.commit()
    before = await _user_count()

    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state={state}",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={browser_token}"},
    )
    assert resp.status_code == 302, resp.text
    _assert_link_error_redirect(resp, "sign-in failed")
    assert await _links_for(user_id) == []
    assert await _user_count() == before


# ---------------------------------------------------------------- AC-8


async def test_authorize_carries_link_user_id_and_replay_refused(app_client, oauth_on):
    headers, user_id = await _sign_up(app_client, "owner@example.com")
    mint = await app_client.post(f"{LINK}/identities/link-token", headers=csrf_headers(headers))
    assert mint.status_code == 201, mint.text
    link_token = mint.json()["link_token"]
    # Mint binds the token to this browser: HttpOnly proof cookie, Lax,
    # scoped to the oauth path, 300s, and not Secure on the http test
    # transport (cookie_secure_for is False in test environment).
    set_cookie = mint.headers.get("set-cookie", "")
    assert "oauth_link_browser=" in set_cookie, set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "Path=/api/v1/auth/oauth" in set_cookie
    assert "Max-Age=300" in set_cookie
    assert "Secure" not in set_cookie
    assert "Domain=" not in set_cookie

    from src.main import app as fastapi_app

    resp = await app_client.get(
        f"{LINK}/testidp/authorize?link={link_token}", follow_redirects=False
    )
    assert resp.status_code == 302, resp.text
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    saved = fastapi_app.state.container.cache.get(oauth_svc.STATE_TTL_HINT + state)
    assert saved["link_user_id"] == user_id
    assert saved["browser_token"] and saved["nonce"]

    replay = await app_client.get(
        f"{LINK}/testidp/authorize?link={link_token}", follow_redirects=False
    )
    assert replay.status_code == 302
    _assert_link_error_redirect(replay, "invalid or expired link token")
    assert unquote(replay.headers["location"]).find("error=invalid or expired link token") >= 0


async def test_link_token_cross_browser_missing_and_wrong_proof(app_client, oauth_on):
    """AC-2/3/4/7: a token minted in browser A fails generically from a
    second client with no/wrong proof, is not consumed, then succeeds in A."""
    from httpx import ASGITransport, AsyncClient

    from src.main import app as fastapi_app

    headers, user_id = await _sign_up(app_client, "owner-cross@example.com")
    mint = await app_client.post(f"{LINK}/identities/link-token", headers=csrf_headers(headers))
    assert mint.status_code == 201, mint.text
    link_token = mint.json()["link_token"]
    url = f"{LINK}/testidp/authorize?link={link_token}"

    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as other:
        # No cookie at all (AC-2).
        missing = await other.get(url, follow_redirects=False)
        assert missing.status_code == 302, missing.text
        _assert_link_error_redirect(missing, "invalid or expired link token")
        assert "oauth_state=" not in missing.headers.get("set-cookie", "")
        # Wrong proof from a different mint (AC-3): identical location (AC-7).
        other.cookies.set("oauth_link_browser", "wrong-proof", domain="test")
        wrong = await other.get(url, follow_redirects=False)
        assert wrong.status_code == 302, wrong.text
        _assert_link_error_redirect(wrong, "invalid or expired link token")
        assert wrong.headers["location"] == missing.headers["location"]

    # Minting browser still succeeds: failures did not consume the token (AC-4).
    resp = await app_client.get(url, follow_redirects=False)
    assert resp.status_code == 302, resp.text
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    saved = fastapi_app.state.container.cache.get(oauth_svc.STATE_TTL_HINT + state)
    assert saved["link_user_id"] == user_id


async def test_link_token_last_mint_wins(app_client, oauth_on):
    """AC-8: minting twice in one browser supersedes the first token there;
    the second proceeds."""
    from src.main import app as fastapi_app

    headers, user_id = await _sign_up(app_client, "owner-twice@example.com")
    first = await app_client.post(f"{LINK}/identities/link-token", headers=csrf_headers(headers))
    assert first.status_code == 201, first.text
    second = await app_client.post(f"{LINK}/identities/link-token", headers=csrf_headers(headers))
    assert second.status_code == 201, second.text
    first_token = first.json()["link_token"]
    second_token = second.json()["link_token"]
    assert first_token != second_token

    stale = await app_client.get(
        f"{LINK}/testidp/authorize?link={first_token}", follow_redirects=False
    )
    assert stale.status_code == 302, stale.text
    _assert_link_error_redirect(stale, "invalid or expired link token")

    resp = await app_client.get(
        f"{LINK}/testidp/authorize?link={second_token}", follow_redirects=False
    )
    assert resp.status_code == 302, resp.text
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    saved = fastapi_app.state.container.cache.get(oauth_svc.STATE_TTL_HINT + state)
    assert saved["link_user_id"] == user_id


async def test_link_callback_provider_mismatch_redirects_to_profile(
    app_client, oauth_on, monkeypatch
):
    """F1: saved state is known (link mode) but provider differs -> profile."""
    _, user_id = await _sign_up(app_client, "mismatch-link@example.com")
    _seed_state("s-mismatch", link_user_id=user_id, provider="other-provider")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-mismatch",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    _assert_link_error_redirect(resp, "invalid or expired state")


async def test_link_callback_browser_token_mismatch_redirects_to_profile(
    app_client, oauth_on, monkeypatch
):
    """F1: saved state is known (link mode) but browser token differs -> profile."""
    _, user_id = await _sign_up(app_client, "browser-mismatch@example.com")
    _seed_state("s-browser-mismatch", link_user_id=user_id)
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-browser-mismatch",
        follow_redirects=False,
        headers={"Cookie": "oauth_state=wrong-token"},
    )
    _assert_link_error_redirect(resp, "invalid or expired state")


async def test_link_callback_identity_failure_redirects_to_profile(
    app_client, oauth_on, monkeypatch
):
    """F1: discovery/exchange fails in link mode -> profile, generic message."""
    _, user_id = await _sign_up(app_client, "identity-fail@example.com")
    _mock_oauth(monkeypatch, sub="sub-fail", email="identity-fail@example.com")

    async def boom(provider, doc, *, code, redirect_uri, code_verifier):
        raise oauth_svc.OAuthError("provider unavailable")

    monkeypatch.setattr(oauth_routes, "exchange_code", boom)
    _seed_state("s-identity-fail", link_user_id=user_id)
    monkeypatch.setattr(oauth_routes, "_redirect_uri", lambda req, pid: "http://test/cb")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-identity-fail",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    _assert_link_error_redirect(resp, "sign-in failed")
    assert await _links_for(user_id) == []


async def test_non_link_callback_failures_stay_on_login(app_client, oauth_on, monkeypatch):
    """F1 control: the same saved-known failures without link mode keep /login."""
    prefix = f"{settings.frontend_url.rstrip('/')}/login?error="
    _seed_state("s-plain-mismatch", provider="other-provider")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-plain-mismatch",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(prefix), resp.headers["location"]
    assert _redirect_error(resp) == "invalid or expired state"

    _seed_state("s-plain-browser")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-plain-browser",
        follow_redirects=False,
        headers={"Cookie": "oauth_state=wrong-token"},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(prefix), resp.headers["location"]
    assert _redirect_error(resp) == "invalid or expired state"

    _mock_oauth(monkeypatch, sub="sub-plain", email="plain@example.com")

    async def boom(provider, doc, *, code, redirect_uri, code_verifier):
        raise oauth_svc.OAuthError("provider unavailable")

    monkeypatch.setattr(oauth_routes, "exchange_code", boom)
    _seed_state("s-plain-identity")
    monkeypatch.setattr(oauth_routes, "_redirect_uri", lambda req, pid: "http://test/cb")
    resp = await app_client.get(
        f"{LINK}/testidp/callback?code=authcode&state=s-plain-identity",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(prefix), resp.headers["location"]
    assert _redirect_error(resp) == "sign-in failed"


def test_link_token_service_single_use_and_expiry():
    cache = TtlCache(ttl_seconds=300)
    token, browser_secret = oauth_svc.mint_link_token(cache, "user-1")
    assert token and browser_secret and token != browser_secret
    entry = cache.get(oauth_svc.LINK_TTL_HINT + token)
    assert entry["user_id"] == "user-1"
    # Only the SHA-256 hex digest is stored, never the plaintext secret.
    import hashlib

    assert entry["browser_secret_hash"] == hashlib.sha256(browser_secret.encode()).hexdigest()
    assert browser_secret.encode() not in str(entry).encode()
    # Missing / wrong proof fails without consuming the token (AC-2/3/4).
    for supplied in (None, "", "wrong-secret"):
        with pytest.raises(oauth_svc.OAuthError) as excinfo:
            oauth_svc.consume_link_token(cache, token, supplied)
        assert excinfo.value.code == "oauth_link_token_invalid"
    assert oauth_svc.consume_link_token(cache, token, browser_secret) == "user-1"
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        oauth_svc.consume_link_token(cache, token, browser_secret)
    assert excinfo.value.code == "oauth_link_token_invalid"

    expired = TtlCache(ttl_seconds=0)
    dead, dead_secret = oauth_svc.mint_link_token(expired, "user-1")
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        oauth_svc.consume_link_token(expired, dead, dead_secret)
    assert excinfo.value.code == "oauth_link_token_invalid"


async def test_link_token_mint_requires_csrf_header(app_client, oauth_on):
    headers, _ = await _sign_up(app_client, "csrf-victim@example.com")
    resp = await app_client.post(f"{LINK}/identities/link-token", headers=headers)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "csrf_rejected"
    assert "link_token" not in resp.text
    assert "oauth_link_browser=" not in resp.headers.get("set-cookie", "")


async def test_link_token_mint_rejects_foreign_origin(app_client, oauth_on):
    headers, _ = await _sign_up(app_client, "origin-victim@example.com")
    resp = await app_client.post(
        f"{LINK}/identities/link-token",
        headers={
            **headers,
            "Origin": "https://evil.example",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "csrf_rejected"


# ---------------------------------------------------------------- AC-3


async def test_identity_routes_require_session(app_client, oauth_on):
    tokens = await register_user(app_client, "keyowner@example.com")
    headers = auth_headers(tokens)
    ws = await create_workspace(app_client, tokens)
    ws_h = {**headers, "X-Workspace-ID": ws["id"]}
    key_resp = await app_client.post(
        "/api/v1/api-keys",
        json={"name": "ci", "permissions": []},
        headers=ws_h,
    )
    assert key_resp.status_code == 201, key_resp.text
    key_headers = {"Authorization": f"Bearer {key_resp.json()['key']}"}
    some_id = "00000000-0000-0000-0000-000000000001"

    for method, path, hdrs in (
        ("GET", f"{LINK}/identities", key_headers),
        ("POST", f"{LINK}/identities/link-token", {**key_headers, **csrf_headers({})}),
        ("DELETE", f"{LINK}/identities/{some_id}", key_headers),
    ):
        resp = await app_client.request(method, path, headers=hdrs)
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["code"] == "api_key_not_allowed"

    for method, path in (
        ("GET", f"{LINK}/identities"),
        ("POST", f"{LINK}/identities/link-token"),
        ("DELETE", f"{LINK}/identities/{some_id}"),
    ):
        resp = await app_client.request(method, path)
        assert resp.status_code == 401, (method, path, resp.text)


# ---------------------------------------------------------------- AC-7


async def test_list_identities_only_callers_stable_order(app_client, oauth_on):
    headers, user_id = await _sign_up(app_client, "lister@example.com")
    _, other_id = await _sign_up(app_client, "other-lister@example.com")
    stamp = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    first = await _insert_identity(
        user_id, subject="sub-a", email="a@example.com", created_at=stamp
    )
    second = await _insert_identity(user_id, subject="sub-b", email=None, created_at=stamp)
    await _insert_identity(other_id, subject="sub-other", email="x@example.com", created_at=stamp)

    resp = await app_client.get(f"{LINK}/identities", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["X-Total-Count"] == "2"
    rows = resp.json()
    assert [r["id"] for r in rows] == sorted([first, second])
    assert all(r["provider"] == "testidp" for r in rows)
    by_id = {r["id"]: r for r in rows}
    assert by_id[first]["email"] == "a@example.com"
    assert by_id[second]["email"] is None
    assert by_id[first]["created_at"].endswith("+00:00")

    again = await app_client.get(f"{LINK}/identities", headers=headers)
    assert [r["id"] for r in again.json()] == [r["id"] for r in rows]


async def test_list_identities_empty(app_client, oauth_on):
    headers, _ = await _sign_up(app_client, "empty@example.com")
    resp = await app_client.get(f"{LINK}/identities", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == []
    assert resp.headers["X-Total-Count"] == "0"


# ---------------------------------------------------------------- AC-2


async def test_unlink_with_remaining_identity_succeeds(app_client, oauth_on):
    headers, user_id = await _sign_up(app_client, "two@example.com")
    a = await _insert_identity(user_id, subject="sub-a")
    await _insert_identity(user_id, subject="sub-b")
    await _set_password_hash("two@example.com", None)

    resp = await app_client.delete(f"{LINK}/identities/{a}", headers=headers)
    assert resp.status_code == 204, resp.text
    assert len(await _links_for(user_id)) == 1


async def test_unlink_last_identity_refused_no_password(app_client, oauth_on):
    headers, user_id = await _sign_up(app_client, "last@example.com")
    link_id = await _insert_identity(user_id, subject="sub-last")
    await _set_password_hash("last@example.com", None)

    resp = await app_client.delete(f"{LINK}/identities/{link_id}", headers=headers)
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "oauth_last_sign_in_method"
    assert len(await _links_for(user_id)) == 1


async def test_unlink_last_refused_when_password_disabled(app_client, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_password_enabled", False)
    headers, user_id = await _sign_up(app_client, "disabledpw@example.com")
    # register_user set a password hash; disabled password sign-in must not
    # count as a remaining method.
    link_id = await _insert_identity(user_id, subject="sub-dis")

    resp = await app_client.delete(f"{LINK}/identities/{link_id}", headers=headers)
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "oauth_last_sign_in_method"
    assert len(await _links_for(user_id)) == 1


async def test_unlink_last_succeeds_with_password_enabled(app_client, oauth_on):
    headers, user_id = await _sign_up(app_client, "withpw@example.com")
    link_id = await _insert_identity(user_id, subject="sub-pw")

    resp = await app_client.delete(f"{LINK}/identities/{link_id}", headers=headers)
    assert resp.status_code == 204, resp.text
    assert await _links_for(user_id) == []


# ---------------------------------------------------------------- AC-9


async def test_unlink_other_users_identity_404(app_client, oauth_on):
    headers, _ = await _sign_up(app_client, "mine@example.com")
    _, other_id = await _sign_up(app_client, "stranger@example.com")
    link_id = await _insert_identity(other_id, subject="sub-stranger")

    resp = await app_client.delete(f"{LINK}/identities/{link_id}", headers=headers)
    assert resp.status_code == 404, resp.text
    assert resp.json()["code"] == "oauth_identity_not_found"
    assert len(await _links_for(other_id)) == 1


async def test_unlink_malformed_id_404_never_500(app_client, oauth_on):
    headers, _ = await _sign_up(app_client, "malformed@example.com")
    resp = await app_client.delete(f"{LINK}/identities/not-a-uuid", headers=headers)
    assert resp.status_code == 404, resp.text
    assert resp.json()["code"] == "not_found"


# ---------------------------------------------------------------- AC-5


async def test_link_unlink_audit_events(app_client, oauth_on):
    _, user_id = await _sign_up(app_client, "audit@example.com")
    bus = RecordingBus()
    async with SessionFactory() as s:
        service = AuthService(s, bus)
        link = await service.link_oauth_identity(
            user_id=user_id,
            provider="testidp",
            subject="sub-audit",
            email="audit-link@example.com",
        )
        await service.unlink_oauth_identity(user_id=user_id, link_id=link.id)

    audits = bus.by_subject(Subjects.AUDIT_ENTRY_CREATED)
    by_action = {p["action"]: p for p, _, _ in audits}
    assert set(by_action) == {"user.oauth_linked", "user.oauth_unlinked"}
    # Count occurrences, not just keys: exactly one unlinked audit per success.
    assert [p["action"] for p, _, _ in audits].count("user.oauth_unlinked") == 1
    for payload in by_action.values():
        assert payload["resource_type"] == "user"
        assert payload["resource_id"] == user_id
        assert payload["actor_user_id"] == user_id
        assert payload["details"] == {"provider": "testidp"}


# ---------------------------------------------------------------- AC-6


async def test_delete_account_removes_identities_and_frees_identity(app_client, oauth_on):
    _, user_id = await _sign_up(app_client, "gone@example.com")
    _, control_id = await _sign_up(app_client, "control@example.com")
    await _insert_identity(user_id, subject="sub-gone")
    await _insert_identity(control_id, subject="sub-control")

    async with SessionFactory() as s:
        await ProfileService(s).delete_account(user_id, "DELETE", password="Password123!")
    assert await _links_for(user_id) == []
    assert len(await _links_for(control_id)) == 1

    _, new_id = await _sign_up(app_client, "reborn@example.com")
    async with SessionFactory() as s:
        await AuthService(s).link_oauth_identity(
            user_id=new_id, provider="testidp", subject="sub-gone", email="gone@example.com"
        )
    assert [r.subject for r in await _links_for(new_id)] == ["sub-gone"]


async def test_delete_account_superuser_removes_identities_and_frees_identity(app_client, oauth_on):
    _, user_id = await _sign_up(app_client, "gone2@example.com")
    _, control_id = await _sign_up(app_client, "control2@example.com")
    _, admin_id = await _sign_up(app_client, "root@example.com")
    await _insert_identity(user_id, subject="sub-gone2")
    await _insert_identity(control_id, subject="sub-control2")

    async with SessionFactory() as s:
        actor = await s.get(User, admin_id)
        actor.is_superuser = True
        await s.commit()
        await ProfileService(s).delete_account_superuser(user_id, actor)
    assert await _links_for(user_id) == []
    assert len(await _links_for(control_id)) == 1

    _, new_id = await _sign_up(app_client, "reborn2@example.com")
    async with SessionFactory() as s:
        await AuthService(s).link_oauth_identity(
            user_id=new_id, provider="testidp", subject="sub-gone2", email="gone2@example.com"
        )
    assert [r.subject for r in await _links_for(new_id)] == ["sub-gone2"]


# ------------------------------------------------------- #2036 concurrent unlink
# The lock-and-recheck, observed on Postgres (precedent
# tests/test_api_key_expiry.py:390-395,429-483,540-635). with_for_update() is a
# no-op on SQLite, so the SQLite gathers below are outcome regressions only;
# the holder tests are the mechanism proof. A holder session locks the user
# row and deletes identity A without committing; the real service unlink on a
# second session must block on the user-row lock, then re-decide against the
# holder's committed state (READ COMMITTED).

# SQLite reproduces the interleaving only partially (precedent
# tests/test_api_key_quota_window.py:220-223): these gathers assert observable
# outcomes on the default suite, not the lock mechanism.


def _raw_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _postgres_reachable(url: str) -> bool:
    dsn = _raw_dsn(url)
    ok = False

    def _probe() -> None:
        nonlocal ok

        async def _ping() -> None:
            conn = await asyncpg.connect(dsn, timeout=5)
            try:
                await conn.execute("SELECT 1")
            finally:
                await conn.close()

        try:
            asyncio.run(_ping())
            ok = True
        except Exception:
            ok = False

    thread = threading.Thread(target=_probe, daemon=True)
    thread.start()
    thread.join(timeout=10)
    return ok


@pytest.fixture(scope="module")
def postgres_url() -> str:
    """Throwaway Postgres via $TEST_POSTGRES_URL or embedded pgserver; skip if none."""
    override = os.environ.get("TEST_POSTGRES_URL")
    if override:
        if not _postgres_reachable(override):
            pytest.skip(f"TEST_POSTGRES_URL is not reachable: {override}")
        yield override
        return

    scratch = Path(tempfile.mkdtemp(prefix="saas-oauth-unlink-pg-"))
    saved = os.environ.get("EMBEDDED_DB_DIR")
    os.environ["EMBEDDED_DB_DIR"] = str(scratch)
    # embedded_uri() is a process-global singleton and the other PG module's
    # teardown kills its postmaster without clearing it, so a stale handle
    # would hand back a dead server's URI. Reset it so this module starts its
    # own, and clear it again on teardown for the next module.
    embedded_mod._started = False
    embedded_mod._handle = None
    try:
        try:
            url: str | None = embedded_uri()
        except Exception as exc:
            pytest.skip(f"postgres unavailable: {exc}")
        try:
            yield url
        finally:
            with suppress(Exception):
                _kill_postmaster()
            embedded_mod._started = False
            embedded_mod._handle = None
            shutil.rmtree(scratch, ignore_errors=True)
    finally:
        os.environ.pop("EMBEDDED_DB_DIR", None)
        if saved is not None:
            os.environ["EMBEDDED_DB_DIR"] = saved


@pytest.fixture
async def pg_session_factory(postgres_url) -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(postgres_url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    finally:
        await engine.dispose()


async def _wait_for_blocked_pid(dsn: str, pid: int, timeout_s: float = 10.0) -> bool:
    conn = await asyncpg.connect(dsn, timeout=5)
    try:
        return await wait_for(
            lambda: conn.fetchval("select pg_blocking_pids($1)", pid),
            timeout_secs=timeout_s,
            interval=0.05,
        )
    finally:
        await conn.close()


async def _seed_pg_unlink_user(factory, *, email: str, password_hash=None):
    async with factory() as s:
        user = User(email=email, display_name="Unlink Race", password_hash=password_hash)
        s.add(user)
        await s.flush()
        a = OAuthAccount(user_id=user.id, provider="testidp", subject="sub-race-a")
        b = OAuthAccount(user_id=user.id, provider="testidp", subject="sub-race-b")
        s.add_all([a, b])
        await s.commit()
        return user.id, a.id, b.id


async def _pg_link_subjects(factory, user_id: str) -> list[str]:
    async with factory() as s:
        stmt = select(OAuthAccount.subject).where(OAuthAccount.user_id == user_id)
        return list((await s.execute(stmt)).scalars().all())


async def _blocked_unlink(
    factory, url, *, user_id, link_id, bus, mutate_holder, preload_user=False
):
    """Holder locks the user row, mutates uncommitted; contended unlink must block.

    Returns the AuthError the contended call raised, or None on success.
    `preload_user` loads the User into the contended session before the holder
    commits (the require_session_user shape), pinning populate_existing.
    """
    async with factory() as contended:
        backend_pid = (await contended.execute(text("select pg_backend_pid()"))).scalar_one()
        if preload_user:
            preloaded = await contended.get(User, user_id)
            assert preloaded is not None and preloaded.password_hash is None
        async with factory() as holder:
            await holder.execute(select(User).where(User.id == user_id).with_for_update())
            await mutate_holder(holder)
            task = asyncio.create_task(
                AuthService(contended, bus).unlink_oauth_identity(user_id=user_id, link_id=link_id)
            )
            try:
                blocked = await _wait_for_blocked_pid(_raw_dsn(url), backend_pid)
                assert blocked, (
                    "the contended unlink never blocked on the holder's user-row lock — "
                    "the lock-first step is missing or held no lock"
                )
                assert not task.done()
                await holder.commit()
                try:
                    await asyncio.wait_for(task, timeout=30)
                    return None
                except AuthError as exc:
                    return exc
            finally:
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task


async def test_unlink_concurrent_two_identities_last_method_refused_postgres(
    pg_session_factory, postgres_url, oauth_on
):
    """AC-1/AC-7: holder removed A; contended unlink of B is refused, B intact, no audit."""
    user_id, a_id, b_id = await _seed_pg_unlink_user(
        pg_session_factory, email="race-last@example.com"
    )

    async def _delete_a(holder):
        await holder.delete(await holder.get(OAuthAccount, a_id))
        await holder.flush()

    bus = RecordingBus()
    exc = await _blocked_unlink(
        pg_session_factory,
        postgres_url,
        user_id=user_id,
        link_id=b_id,
        bus=bus,
        mutate_holder=_delete_a,
    )
    assert exc is not None and exc.code == "oauth_last_sign_in_method"
    assert await _pg_link_subjects(pg_session_factory, user_id) == ["sub-race-b"]
    assert bus.actions().count("user.oauth_unlinked") == 0


async def test_unlink_concurrent_same_identity_not_found_postgres(
    pg_session_factory, postgres_url, oauth_on
):
    """AC-4/AC-7: holder removed the target; contended same-identity unlink is 404-code."""
    user_id, a_id, b_id = await _seed_pg_unlink_user(
        pg_session_factory, email="race-same@example.com"
    )

    async def _delete_a(holder):
        await holder.delete(await holder.get(OAuthAccount, a_id))
        await holder.flush()

    bus = RecordingBus()
    exc = await _blocked_unlink(
        pg_session_factory,
        postgres_url,
        user_id=user_id,
        link_id=a_id,
        bus=bus,
        mutate_holder=_delete_a,
    )
    assert exc is not None and exc.code == "oauth_identity_not_found"
    assert await _pg_link_subjects(pg_session_factory, user_id) == ["sub-race-b"]
    assert bus.actions().count("user.oauth_unlinked") == 0


async def test_unlink_concurrent_with_password_succeeds_postgres(
    pg_session_factory, postgres_url, oauth_on
):
    """AC-6/AC-7 + stale-preload pin: holder sets a password and removes A.

    The contended session preloaded the passwordless User (the
    require_session_user shape); after the holder commits, the lock select
    must refresh that row, so unlinking B succeeds on the password method
    instead of refusing against the stale password_hash.
    """
    user_id, a_id, b_id = await _seed_pg_unlink_user(
        pg_session_factory, email="race-pw@example.com"
    )

    async def _set_password_and_delete_a(holder):
        locked = (
            await holder.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one()
        locked.password_hash = f"hash-{uuid.uuid4()}"
        await holder.delete(await holder.get(OAuthAccount, a_id))
        await holder.flush()

    bus = RecordingBus()
    exc = await _blocked_unlink(
        pg_session_factory,
        postgres_url,
        user_id=user_id,
        link_id=b_id,
        bus=bus,
        mutate_holder=_set_password_and_delete_a,
        preload_user=True,
    )
    assert exc is None
    assert await _pg_link_subjects(pg_session_factory, user_id) == []
    assert bus.actions().count("user.oauth_unlinked") == 1


async def test_unlink_concurrent_two_of_three_gather_sqlite(app_client, oauth_on):
    """AC-3 (SQLite outcome regression): both succeed, the third remains."""
    headers, user_id = await _sign_up(app_client, "gather-three@example.com")
    a = await _insert_identity(user_id, subject="sub-three-a")
    b = await _insert_identity(user_id, subject="sub-three-b")
    c = await _insert_identity(user_id, subject="sub-three-c")
    await _set_password_hash("gather-three@example.com", None)

    resp_a, resp_b = await asyncio.gather(
        app_client.delete(f"{LINK}/identities/{a}", headers=headers),
        app_client.delete(f"{LINK}/identities/{b}", headers=headers),
    )
    assert [resp_a.status_code, resp_b.status_code] == [204, 204], (resp_a.text, resp_b.text)
    assert [r.id for r in await _links_for(user_id)] == [c]


async def test_unlink_concurrent_with_password_gather_sqlite(app_client, oauth_on):
    """AC-6 (SQLite outcome regression): password remains, both succeed, none left."""
    headers, user_id = await _sign_up(app_client, "gather-pw@example.com")
    a = await _insert_identity(user_id, subject="sub-gatherpwa")
    b = await _insert_identity(user_id, subject="sub-gatherpwb")

    resp_a, resp_b = await asyncio.gather(
        app_client.delete(f"{LINK}/identities/{a}", headers=headers),
        app_client.delete(f"{LINK}/identities/{b}", headers=headers),
    )
    assert [resp_a.status_code, resp_b.status_code] == [204, 204], (resp_a.text, resp_b.text)
    assert await _links_for(user_id) == []
