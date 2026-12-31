"""OAuth/SSO login + registration/password kill-switches. No network: provider
exchanges are monkeypatched at the service-module boundary."""

import json
import logging
from dataclasses import replace
from urllib.parse import quote

import httpx
import pytest
from sqlalchemy import func, select

from src.db.session import SessionFactory
from src.models.oauth import OAuthAccount
from src.models.workspace import User
from src.services import oauth as oauth_svc
from src.settings import settings
from tests.conftest import auth_headers, break_single_workspace_join, register_user
from tests.test_auth_2fa_sessions import _totp_for

# Shared by _mock_oauth's default and the scoped lookup so an edit to the mock
# email cannot leave the lookup raising NoResultFound.
SSO_EMAIL = "sso@example.com"

PROVIDERS = [
    {
        "id": "testidp",
        "display_name": "Test IdP",
        "authorize_url": "https://idp.example/authorize",
        "token_url": "https://idp.example/token",
        "userinfo_url": "https://idp.example/userinfo",
        "client_id": "cid",
        "client_secret": "csecret",
    }
]

# GitHub is plain OAuth2: no discovery document, no id_token, and /user hides
# the address when the user keeps it private (emails_url carries it).
GITHUB = {
    "id": "github",
    "display_name": "GitHub",
    "authorize_url": "https://github.com/login/oauth/authorize",
    "token_url": "https://github.com/login/oauth/access_token",
    "userinfo_url": "https://api.github.com/user",
    "emails_url": "https://api.github.com/user/emails",
    "client_id": "cid",
    "client_secret": "csecret",
    "scopes": "read:user user:email",
}


class _Resp:
    def __init__(self, payload, url="https://provider.test/x", status=200, headers=None):
        self._payload = payload
        self._request = httpx.Request("GET", url)
        self._status = status
        self.headers = dict(headers or {})

    def raise_for_status(self):
        if self._status >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self._status}",
                request=self._request,
                response=httpx.Response(self._status, request=self._request),
            )
        return None

    def json(self):
        return self._payload


class _EmailsClient:
    """One-shot httpx stand-in, so _verified_email can be called directly."""

    def __init__(self, payload, status_code=200):
        self._resp = _Resp(payload, status=status_code)

    async def get(self, url, headers=None):
        return self._resp


def _fake_httpx(
    monkeypatch,
    *,
    user,
    emails,
    user_status=200,
    emails_status=200,
    token_status=200,
    discovery_status=200,
    org_pages=None,
    orgs_status=200,
):
    """Serve the token exchange, discovery, /user and /user/emails from literals;
    returns the URLs requested. emails=None marks that endpoint as off-limits. A
    *_status above 399 makes that endpoint answer with an error. org_pages is a
    list of (payload, headers) served in order on successive /orgs calls;
    orgs=None (the default here, org_pages=None) marks /orgs as off-limits."""
    calls: list[str] = []
    org_calls = {"n": 0}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, **kwargs):
            calls.append(url)
            return _Resp({"access_token": "at", "access_token_type": "bearer"}, url, token_status)

        async def get(self, url, **kwargs):
            calls.append(url)
            if ".well-known" in url:
                return _Resp({}, url, discovery_status)
            if "/orgs" in url:
                if org_pages is None:
                    raise AssertionError(f"orgs endpoint must not be called ({url})")
                idx = org_calls["n"]
                org_calls["n"] += 1
                payload, headers = org_pages[idx]
                return _Resp(payload, url, orgs_status, headers=headers)
            if url.endswith("/emails"):
                if emails is None:
                    raise AssertionError(f"emails endpoint must not be called ({url})")
                return _Resp(emails, url, emails_status)
            return _Resp(user, url, user_status)

    monkeypatch.setattr(oauth_svc.httpx, "AsyncClient", _Client)
    return calls


@pytest.fixture
def github_on(monkeypatch):
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([GITHUB]))
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)
    yield
    monkeypatch.setattr(settings, "oauth_providers", "")
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)


@pytest.fixture
def oauth_on(monkeypatch):
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(PROVIDERS))
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)
    monkeypatch.setattr(settings, "auth_password_enabled", True)
    yield
    monkeypatch.setattr(settings, "oauth_providers", "")
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)
    monkeypatch.setattr(settings, "auth_password_enabled", True)


async def _user_count() -> int:
    async with SessionFactory() as s:
        return (await s.execute(select(func.count()).select_from(User))).scalar_one()


async def _link_count(provider: str | None, user_id: str) -> int:
    async with SessionFactory() as s:
        query = (
            select(func.count()).select_from(OAuthAccount).where(OAuthAccount.user_id == user_id)
        )
        if provider is not None:
            query = query.where(OAuthAccount.provider == provider)
        return (await s.execute(query)).scalar_one()


async def test_config_reflects_flags(app_client, oauth_on, monkeypatch):
    resp = await app_client.get("/api/v1/auth/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["registration_enabled"] is True
    assert body["password_enabled"] is True
    assert body["oauth_enabled"] is True
    assert body["providers"] == [{"id": "testidp", "display_name": "Test IdP"}]
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    monkeypatch.setattr(settings, "auth_password_enabled", False)
    monkeypatch.setattr(settings, "oauth_providers", "")
    resp = await app_client.get("/api/v1/auth/config")
    body = resp.json()
    assert body == {
        "registration_enabled": False,
        "password_enabled": False,
        "oauth_enabled": False,
        "providers": [],
    }


def _assert_oauth_state_cleared(resp):
    raw = resp.headers.get("set-cookie", "")
    values = resp.headers.get_list("set-cookie") if hasattr(resp.headers, "get_list") else [raw]
    candidates = values or [raw]
    assert any(
        "oauth_state=" in v and ("Max-Age=0" in v or "max-age=0" in v) for v in candidates
    ), f"oauth_state deletion header missing: {raw!r}"


_SENTINEL = "sentinel-secret-do-not-log"


def _valid_entry(provider_id, **overrides):
    entry = {
        "id": provider_id,
        "authorize_url": "https://idp.example/authorize",
        "token_url": "https://idp.example/token",
        "client_id": "cid",
        "client_secret": _SENTINEL,
    }
    entry.update(overrides)
    return entry


def test_validated_providers_distinguishes_blank_malformed_and_non_list(monkeypatch):
    # T001 / M1: the helper parses the raw string, so empty is not an error
    # but malformed and non-list JSON each produce exactly one rejection,
    # and neither rejection carries the raw text (which may hold a secret).
    for blank in ("", "   \n\t  "):
        monkeypatch.setattr(settings, "oauth_providers", blank)
        valid, rejections = oauth_svc.validated_oauth_providers()
        assert valid == []
        assert rejections == []

    monkeypatch.setattr(
        settings, "oauth_providers", '{"client_secret": "' + _SENTINEL + '" not json'
    )
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert valid == []
    assert len(rejections) == 1
    assert "not valid json" in rejections[0].lower()
    assert _SENTINEL not in rejections[0]

    monkeypatch.setattr(settings, "oauth_providers", '{"id": "x"}')
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert valid == []
    assert len(rejections) == 1
    assert "not a list" in rejections[0].lower()


def test_validated_providers_mixed_entries_first_valid_wins(monkeypatch):
    # T002 / PC2-M1: one rejection per bad entry with the reason named,
    # whitespace-only id/credentials/endpoints count as missing, duplicate
    # ids keep the first valid entry, and no secret reaches a rejection.
    good = _valid_entry("good", display_name="Good")
    entries = [
        good,
        _valid_entry("no-secret", client_secret=""),
        {k: v for k, v in _valid_entry("no-client").items() if k != "client_id"},
        {k: v for k, v in _valid_entry("x").items() if k != "id"},
        _valid_entry(""),
        _valid_entry("   "),
        _valid_entry(123),
        "not-a-dict",
        _valid_entry("good"),
        _valid_entry("late-valid", client_secret=""),
        _valid_entry("late-valid"),
        _valid_entry("no-endpoints", authorize_url="", token_url=""),
        _valid_entry("auth-only", token_url=""),
        {
            "id": "disc",
            "discovery_url": "https://idp.example/.well-known/openid-configuration",
            "client_id": "cid",
            "client_secret": _SENTINEL,
        },
        {
            "id": "issuer-only",
            "issuer": "https://idp.example",
            "client_id": "cid",
            "client_secret": _SENTINEL,
        },
        _valid_entry("ws-client", client_id="  "),
        _valid_entry("ws-secret", client_secret="   "),
        _valid_entry(
            "ws-endpoints", discovery_url=" ", issuer=" ", authorize_url=" ", token_url="  "
        ),
        _valid_entry("ws-scopes", scopes="   "),
    ]
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(entries))
    valid, rejections = oauth_svc.validated_oauth_providers()

    assert [p.id for p in valid] == ["good", "late-valid", "disc", "issuer-only", "ws-scopes"]
    assert len(rejections) == len(entries) - 5
    joined = "\n".join(rejections)
    assert _SENTINEL not in joined
    assert "missing client credentials" in joined
    assert joined.count("missing client credentials") == 5
    assert "duplicate" in joined and "'good'" in joined
    assert joined.count("no usable endpoints") == 3
    assert "not an object" in joined

    assert oauth_svc.get_provider("good").label == "Good"
    assert oauth_svc.get_provider("late-valid").id == "late-valid"
    assert oauth_svc.get_provider("ws-scopes").scopes == oauth_svc.DEFAULT_SCOPES
    for rejected_id in ("no-secret", "no-endpoints", "ws-client", "disc-unknown"):
        with pytest.raises(oauth_svc.OAuthError) as excinfo:
            oauth_svc.get_provider(rejected_id)
        assert excinfo.value.code == "oauth_provider_unknown"


async def test_auth_config_advertises_only_valid_providers(app_client, monkeypatch):
    # T002: a non-dict entry previously crashed this route; invalid,
    # duplicate and endpoint-less entries are excluded, secrets never served.
    entries = [
        _valid_entry("good", display_name="Good"),
        _valid_entry("no-secret", client_secret=""),
        "not-a-dict",
        _valid_entry("good"),
        {
            "id": "issuer-only",
            "issuer": "https://idp.example",
            "client_id": "cid",
            "client_secret": _SENTINEL,
        },
    ]
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(entries))
    resp = await app_client.get("/api/v1/auth/config")
    assert resp.status_code == 200
    assert _SENTINEL not in resp.text
    body = resp.json()
    assert body["oauth_enabled"] is True
    assert body["providers"] == [
        {"id": "good", "display_name": "Good"},
        {"id": "issuer-only", "display_name": "issuer-only"},
    ]

    monkeypatch.setattr(
        settings,
        "oauth_providers",
        json.dumps([_valid_entry("no-secret", client_secret=""), "not-a-dict"]),
    )
    resp = await app_client.get("/api/v1/auth/config")
    assert resp.status_code == 200
    assert _SENTINEL not in resp.text
    body = resp.json()
    assert body["oauth_enabled"] is False
    assert body["providers"] == []

    monkeypatch.setattr(settings, "oauth_providers", "")
    resp = await app_client.get("/api/v1/auth/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["oauth_enabled"] is False
    assert body["providers"] == []


async def test_authorize_redirects_with_state(app_client, oauth_on):
    resp = await app_client.get("/api/v1/auth/oauth/testidp/authorize", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("https://idp.example/authorize?")
    assert "state=" in resp.headers["location"]
    assert "nonce=" in resp.headers["location"]
    assert "code_challenge_method=S256" in resp.headers["location"]
    assert "code_challenge=" in resp.headers["location"]
    assert "code_verifier" not in resp.headers["location"]
    raw = resp.headers.get("set-cookie", "")
    assert "oauth_state=" in raw, raw
    attrs = raw.split(";", 1)[1] if ";" in raw else ""
    assert "HttpOnly" in attrs, raw
    assert "SameSite=lax" in raw
    assert "Path=/api/v1/auth/oauth" in raw
    assert "Max-Age=300" in raw


async def test_unknown_provider_404(app_client, oauth_on):
    resp = await app_client.get("/api/v1/auth/oauth/nope/authorize", follow_redirects=False)
    assert resp.status_code == 404


def _mock_oauth(
    monkeypatch,
    *,
    sub="sub-1",
    email=SSO_EMAIL,
    jwks_uri=None,
    userinfo=None,
    claims=None,
    email_verified=True,
):
    async def fake_discovery(provider, cache):
        return {
            "authorization_endpoint": provider.authorize_url,
            "token_endpoint": provider.token_url,
            "userinfo_endpoint": provider.userinfo_url,
            "jwks_uri": jwks_uri,
        }

    async def fake_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        assert code == "authcode"
        # Only the state entry knows this string, so the callback can satisfy it
        # by reading the PKCE verifier out of the entry it just consumed.
        assert code_verifier == "verifier-abc"
        return {"access_token": "at", "id_token": "fake-id-token" if claims is not None else None}

    async def fake_userinfo(provider, doc, access_token):
        if userinfo is not None:
            payload = dict(userinfo)
        else:
            payload = {"sub": sub, "email": email, "name": "Sso User"}
        if "email_verified" not in payload and email_verified is not None:
            payload["email_verified"] = email_verified
        return payload

    async def fake_claims(provider, doc, id_token, cache, *, expected_nonce=None):
        payload = dict(claims)
        if "email_verified" not in payload and email_verified is not None:
            payload["email_verified"] = email_verified
        return payload

    monkeypatch.setattr(oauth_svc, "_discovery", fake_discovery)
    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", fake_exchange)
    monkeypatch.setattr(oauth_routes, "fetch_userinfo", fake_userinfo)
    if claims is not None:
        monkeypatch.setattr(oauth_routes, "claims_from_id_token", fake_claims)


def _mock_discovery(monkeypatch, doc):
    """Real fetch_userinfo / exchange_code against a canned discovery document."""

    async def fake_discovery(provider, cache):
        return dict(doc)

    async def fake_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        return {"access_token": "at", "id_token": None}

    monkeypatch.setattr(oauth_svc, "_discovery", fake_discovery)
    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", fake_exchange)


# A discovery-mode provider: no explicit endpoints, one anchor host (idp.example).
DISCOVERY = {
    "id": "oidcidp",
    "display_name": "OIDC IdP",
    "discovery_url": "https://idp.example/.well-known/openid-configuration",
    "emails_url": "https://userinfo.idp.example/user/emails",
    "client_id": "cid",
    "client_secret": "csecret",
}


@pytest.fixture
def oidc_on(monkeypatch):
    def _set(emails_url: str) -> None:
        monkeypatch.setattr(
            settings,
            "oauth_providers",
            json.dumps([{**DISCOVERY, "emails_url": emails_url}]),
        )
        monkeypatch.setattr(settings, "auth_allow_registration", True)
        monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)

    _set(DISCOVERY["emails_url"])
    yield _set
    monkeypatch.setattr(settings, "oauth_providers", "")
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)


_BROWSER_TOKEN = "browser-token-abc"
_NONCE = "nonce-abc"


async def _callback(
    app_client,
    monkeypatch,
    state="s",
    provider="testidp",
    *,
    cookie=_BROWSER_TOKEN,
    nonce=_NONCE,
    browser_token=_BROWSER_TOKEN,
):
    # Seed a valid state entry the way /authorize would. `cookie=None`
    # presents no oauth_state cookie; any other value is sent verbatim
    # (wrong and non-ASCII values included).
    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "_redirect_uri", lambda req, pid: "http://test/cb")
    from src.main import app as fastapi_app

    fastapi_app.state.container.cache.set(
        oauth_svc.STATE_TTL_HINT + state,
        {
            "provider": provider,
            "redirect_uri": "http://test/cb",
            "code_verifier": "verifier-abc",
            "nonce": nonce,
            "browser_token": browser_token,
        },
    )
    # Latin-1 bytes: httpx rejects non-ASCII str headers, and latin-1 is the
    # encoding Starlette decodes cookie bytes with server-side.
    headers = {"Cookie": f"oauth_state={cookie}".encode("latin-1")} if cookie is not None else None
    if cookie is None:
        try:
            app_client.cookies.delete("oauth_state")
        except Exception:
            pass
    resp = await app_client.get(
        f"/api/v1/auth/oauth/{provider}/callback?code=authcode&state={state}",
        follow_redirects=False,
        headers=headers,
    )
    return fastapi_app.state.container.cache, resp


async def _assert_failure_charged(attempt):
    """Budget is 1: the first failure redirects to login, the second is 429."""
    first = await attempt()
    assert first.status_code == 302, first.text
    assert "/login?error=" in first.headers["location"]
    second = await attempt()
    assert second.status_code == 429, second.text
    assert "Retry-After" in second.headers


async def _bogus_callback(client, provider="testidp"):
    return await client.get(
        f"/api/v1/auth/oauth/{provider}/callback?code=x&state=bogus", follow_redirects=False
    )


async def test_oauth_new_user_allowed(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"].startswith("http://localhost:5173/oauth/callback?code=")
    _assert_oauth_state_cleared(resp)
    assert await _user_count() == before + 1
    code = resp.headers["location"].split("code=")[1]
    tokens = await app_client.post("/api/v1/auth/oauth/token", json={"code": code})
    assert tokens.status_code == 200, tokens.text
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(tokens.json()))
    assert me.status_code == 200
    assert me.json()["email"] == SSO_EMAIL
    # Reuse is rejected (single-use code).
    again = await app_client.post("/api/v1/auth/oauth/token", json={"code": code})
    assert again.status_code == 400


async def test_callback_refused_id_token_fails_login(app_client, oauth_on, monkeypatch):
    """A provider that sends an `id_token` the pin refuses has failed the login. A
    conformant OIDC response also carries an `access_token`, so without this the
    userinfo path completed the login anyway and created the user."""
    _mock_oauth(monkeypatch)

    async def fake_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        return {"access_token": "at", "id_token": "refused"}

    seen = {}

    async def refuse_claims(provider, doc, id_token, cache, *, expected_nonce=None):
        seen["expected_nonce"] = expected_nonce
        return None

    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", fake_exchange)
    monkeypatch.setattr(oauth_routes, "claims_from_id_token", refuse_claims)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=")
    assert seen["expected_nonce"] == _NONCE
    _assert_oauth_state_cleared(resp)
    assert await _user_count() == before


async def test_oauth_existing_user_links_by_subject(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="s1")
    assert first.status_code == 302
    before = await _user_count()
    _, second = await _callback(app_client, monkeypatch, state="s2")
    assert second.status_code == 302
    assert await _user_count() == before  # linked, not duplicated


async def test_oauth_same_provider_new_subject_links_same_user(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="s1")
    assert first.status_code == 302
    before = await _user_count()
    # Same email from a different subject still links to the same user, which
    # leaves two rows under one (user_id, provider) -- the documented
    # one-to-many cardinality, not a duplicate user.
    _mock_oauth(monkeypatch, sub="sub-other")
    _, second = await _callback(app_client, monkeypatch, state="s2")
    assert second.status_code == 302
    assert await _user_count() == before
    async with SessionFactory() as s:
        user_id = (await s.execute(select(User.id).where(User.email == SSO_EMAIL))).scalar_one()
    same_provider_count = await _link_count("testidp", user_id)
    assert same_provider_count == 2
    # Total across providers catches a row another provider adds, which the
    # testidp count above cannot see.
    assert await _link_count(provider=None, user_id=user_id) == same_provider_count


async def test_oauth_callback_survives_join_failure(app_client, oauth_on, monkeypatch):
    # A failed join is log-only: the rollback it needs expires every loaded
    # instance, and reading the user for the log line would be a lazy load.
    monkeypatch.setattr(settings, "single_workspace", True)
    await break_single_workspace_join(app_client)
    _mock_oauth(monkeypatch)

    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"].startswith("http://localhost:5173/oauth/callback?code=")
    code = resp.headers["location"].split("code=")[1]
    tokens = await app_client.post("/api/v1/auth/oauth/token", json={"code": code})
    assert tokens.status_code == 200, tokens.text
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(tokens.json()))
    assert me.status_code == 200, me.text
    assert me.json()["workspaces"] == []


async def test_oauth_callback_joins_before_issuing_tokens(app_client, oauth_on, monkeypatch):
    # The join can roll back and hand back a different instance, so issue_tokens
    # has to be called after it and with whatever it returned.
    import src.api.routes.oauth as oauth_routes
    from src.services.auth import AuthService

    _mock_oauth(monkeypatch)
    order: list[str] = []
    handed: list[User] = []
    received: list[User] = []
    real_issue = AuthService.issue_tokens

    async def rec_join(db, container, user):
        order.append("join")
        # A real failed join re-reads the user in another session, so mimic that
        # here: a distinct instance makes the identity assertion below bite.
        async with SessionFactory() as other:
            handed.append(await AuthService(other).get_user(user.id))
        return handed[-1]

    async def rec_issue(self, user, **kwargs):
        order.append("tokens")
        received.append(user)
        return await real_issue(self, user, **kwargs)

    monkeypatch.setattr(oauth_routes, "_join_single_workspace_best_effort", rec_join)
    monkeypatch.setattr(AuthService, "issue_tokens", rec_issue)

    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert order == ["join", "tokens"]
    assert received == handed


async def test_oauth_2fa_user_is_joined(app_client, oauth_on, monkeypatch):
    # A 2FA-enrolled OAuth user is parked for the challenge before any join
    # used to run, so they ended up with no workspace at all.
    monkeypatch.setattr(settings, "single_workspace", True)
    owner = await register_user(app_client, "owner@example.com")
    ws_id = (await app_client.get("/api/v1/auth/me", headers=auth_headers(owner))).json()[
        "workspaces"
    ][0]["id"]
    # Enrol outside the single-workspace window so only the OAuth callback can join.
    monkeypatch.setattr(settings, "single_workspace", False)
    sso = await register_user(app_client, SSO_EMAIL)
    setup_token, code = await _totp_for(app_client, auth_headers(sso))
    enabled = await app_client.post(
        "/api/v1/auth/2fa/enable",
        json={"setup_token": setup_token, "code": code},
        headers=auth_headers(sso),
    )
    assert enabled.status_code == 200, enabled.text
    backup_code = enabled.json()["backup_codes"][0]
    monkeypatch.setattr(settings, "single_workspace", True)
    # A verified provider assertion may link only a locally verified password
    # account; mark this one verified so the callback reaches the 2FA path.
    from src.core.dates import now_utc

    async with SessionFactory() as s:
        account = (await s.execute(select(User).where(User.email == SSO_EMAIL))).scalar_one()
        account.email_verified_at = now_utc()
        await s.commit()

    _mock_oauth(monkeypatch)
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    _assert_oauth_state_cleared(resp)
    tokens = await app_client.post(
        "/api/v1/auth/oauth/token", json={"code": resp.headers["location"].split("code=")[1]}
    )
    assert tokens.json()["two_factor_required"] is True
    done = await app_client.post(
        "/api/v1/auth/2fa/login",
        json={"challenge_token": tokens.json()["challenge_token"], "code": backup_code},
    )
    assert done.status_code == 200, done.text
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(done.json()))
    assert [w["id"] for w in me.json()["workspaces"]] == [ws_id]


async def test_oauth_callback_account_gone_redirects(app_client, oauth_on, monkeypatch):
    # The join's "account no longer exists" guard must leave the browser flow
    # as a redirect, not a JSON 401 body mid-redirect. The failure is charged
    # (see the rule in src/core/security/ratelimit.py), so with a budget of
    # one the first attempt redirects and the second is a 429.
    from src.services.auth import AuthService

    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    monkeypatch.setattr(settings, "single_workspace", True)
    await break_single_workspace_join(app_client)
    _mock_oauth(monkeypatch)

    async def gone(self, user_id):
        return None

    monkeypatch.setattr(AuthService, "get_user", gone)
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    _assert_oauth_state_cleared(resp)
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 429, resp.text
    assert "Retry-After" in resp.headers


async def test_oauth_callback_missing_params_charges_budget(app_client, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)

    async def attempt():
        return await app_client.get("/api/v1/auth/oauth/testidp/callback", follow_redirects=False)

    await _assert_failure_charged(attempt)


async def test_oauth_callback_invalid_state_charges_budget(app_client, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    await _assert_failure_charged(lambda: _bogus_callback(app_client))


async def test_oauth_callback_provider_mismatch_charges_budget(app_client, oauth_on, monkeypatch):
    from src.main import app as fastapi_app

    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)

    async def attempt():
        fastapi_app.state.container.cache.set(
            oauth_svc.STATE_TTL_HINT + "mismatch",
            {
                "provider": "otheridp",
                "redirect_uri": "http://test/cb",
                "code_verifier": "verifier-abc",
                "nonce": _NONCE,
                "browser_token": _BROWSER_TOKEN,
            },
        )
        return await app_client.get(
            "/api/v1/auth/oauth/testidp/callback?code=authcode&state=mismatch",
            follow_redirects=False,
        )

    await _assert_failure_charged(attempt)


async def test_oauth_callback_upstream_failure_charges_budget(app_client, oauth_on, monkeypatch):
    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    _mock_oauth(monkeypatch)

    async def boom(provider, doc, *, code, redirect_uri, code_verifier):
        raise oauth_svc.OAuthError("upstream down")

    monkeypatch.setattr(oauth_routes, "exchange_code", boom)

    async def attempt():
        _, resp = await _callback(app_client, monkeypatch)
        return resp

    await _assert_failure_charged(attempt)


async def test_oauth_callback_registration_disabled_charges_budget(
    app_client, oauth_on, monkeypatch
):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    _mock_oauth(monkeypatch, email="newcharged@example.com")

    async def attempt():
        _, resp = await _callback(app_client, monkeypatch)
        return resp

    await _assert_failure_charged(attempt)


async def test_oauth_callback_token_issue_failure_charges_budget(app_client, oauth_on, monkeypatch):
    from src.services.auth import AuthService

    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    _mock_oauth(monkeypatch)

    async def boom(self, user, **kwargs):
        raise RuntimeError("mint failed")

    monkeypatch.setattr(AuthService, "issue_tokens", boom)

    async def attempt():
        _, resp = await _callback(app_client, monkeypatch)
        return resp

    await _assert_failure_charged(attempt)


async def test_oauth_callback_success_leaves_budget_unchanged(app_client, oauth_on, monkeypatch):
    # Budget 2, strong form: fail (302) -> success -> fail (302, so the
    # success did not charge) -> fail (429, so the success did not clear).
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 2)
    _mock_oauth(monkeypatch)

    first = await _bogus_callback(app_client)
    assert first.status_code == 302, first.text
    assert "/login?error=" in first.headers["location"]

    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"].startswith("http://localhost:5173/oauth/callback?code=")
    code = resp.headers["location"].split("code=")[1]
    tokens = await app_client.post("/api/v1/auth/oauth/token", json={"code": code})
    assert tokens.status_code == 200, tokens.text
    assert tokens.json().get("access_token")

    second = await _bogus_callback(app_client)
    assert second.status_code == 302, second.text
    assert "/login?error=" in second.headers["location"]

    third = await _bogus_callback(app_client)
    assert third.status_code == 429, third.text
    assert "Retry-After" in third.headers


async def test_oauth_callback_2fa_park_leaves_budget_unchanged(app_client, oauth_on, monkeypatch):
    # Same strong sequence as the completed-sign-in case, with the 2FA park
    # as the success shape: it must neither charge nor clear.
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 2)
    sso = await register_user(app_client, SSO_EMAIL)
    setup_token, totp_code = await _totp_for(app_client, auth_headers(sso))
    enabled = await app_client.post(
        "/api/v1/auth/2fa/enable",
        json={"setup_token": setup_token, "code": totp_code},
        headers=auth_headers(sso),
    )
    assert enabled.status_code == 200, enabled.text
    # The verified provider assertion may link only a locally verified
    # password account; mark this one verified so the callback reaches the park.
    from src.core.dates import now_utc

    async with SessionFactory() as s:
        account = (await s.execute(select(User).where(User.email == SSO_EMAIL))).scalar_one()
        account.email_verified_at = now_utc()
        await s.commit()

    _mock_oauth(monkeypatch)
    first = await _bogus_callback(app_client)
    assert first.status_code == 302, first.text

    _, resp = await _callback(app_client, monkeypatch, state="park1")
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"].startswith("http://localhost:5173/oauth/callback?code=")
    code = resp.headers["location"].split("code=")[1]
    tokens = await app_client.post("/api/v1/auth/oauth/token", json={"code": code})
    assert tokens.status_code == 200, tokens.text
    assert tokens.json()["two_factor_required"] is True

    second = await _bogus_callback(app_client)
    assert second.status_code == 302, second.text
    assert "/login?error=" in second.headers["location"]

    third = await _bogus_callback(app_client)
    assert third.status_code == 429, third.text
    assert "Retry-After" in third.headers


async def test_oauth_callback_budget_isolated_per_provider(app_client, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    other = {**PROVIDERS[0], "id": "otheridp", "display_name": "Other IdP"}
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([PROVIDERS[0], other]))

    first = await _bogus_callback(app_client)
    assert first.status_code == 302, first.text
    capped = await _bogus_callback(app_client)
    assert capped.status_code == 429, capped.text

    # A different provider from the same address is not throttled.
    other_resp = await _bogus_callback(app_client, provider="otheridp")
    assert other_resp.status_code == 302, other_resp.text
    assert "/login?error=" in other_resp.headers["location"]


async def test_oauth_callback_budget_isolated_per_address(app, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.7", 40000)),
        base_url="http://test",
    ) as ip_a:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("198.51.100.9", 40000)),
            base_url="http://test",
        ) as ip_b:
            first = await _bogus_callback(ip_a)
            assert first.status_code == 302, first.text
            capped = await _bogus_callback(ip_a)
            assert capped.status_code == 429, capped.text

            # A different address to the same provider is not throttled.
            other_resp = await _bogus_callback(ip_b)
            assert other_resp.status_code == 302, other_resp.text
            assert "/login?error=" in other_resp.headers["location"]


async def test_oauth_callback_non_401_join_error_propagates(app_client, oauth_on, monkeypatch):
    # Only the helper's 401 account-gone guard may become a login redirect;
    # any other HTTPException (e.g. a 503 from the join) must propagate.
    from fastapi import HTTPException, status

    import src.api.routes.oauth as oauth_routes

    _mock_oauth(monkeypatch)

    async def boom(db, container, user):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "join down")

    monkeypatch.setattr(oauth_routes, "_join_single_workspace_best_effort", boom)
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 503, resp.text


async def test_oauth_new_user_blocked_when_registration_disabled(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch, email="newblocked@example.com")
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302
    assert "registration" in resp.headers["location"]
    _assert_oauth_state_cleared(resp)
    assert await _user_count() == before


async def test_oauth_existing_user_logs_in_when_registration_disabled(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="s1")
    assert first.status_code == 302
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    before = await _user_count()
    _, second = await _callback(app_client, monkeypatch, state="s2")
    assert second.status_code == 302
    assert "/oauth/callback?code=" in second.headers["location"]
    assert await _user_count() == before


def test_oauth_auto_link_verified_only_defaults_true():
    assert type(settings).model_fields["oauth_auto_link_verified_email_only"].default is True


@pytest.mark.parametrize("flag", [True, "true", "TRUE", 1, "yes"])
def test_normalize_identity_email_verified_affirmative(flag):
    identity = oauth_svc.normalize_identity(
        provider_id="p",
        claims=None,
        userinfo={"sub": "1", "email": "a@example.com", "email_verified": flag},
    )
    assert identity["email_verified"] is True


@pytest.mark.parametrize("flag", [False, "false", "FALSE", 0, "0", "no", "", None])
def test_normalize_identity_email_verified_non_affirmative(flag):
    identity = oauth_svc.normalize_identity(
        provider_id="p",
        claims=None,
        userinfo={"sub": "1", "email": "a@example.com", "email_verified": flag},
    )
    assert identity["email_verified"] is False


def test_normalize_identity_email_verified_missing_is_unverified():
    identity = oauth_svc.normalize_identity(
        provider_id="p", claims=None, userinfo={"sub": "1", "email": "a@example.com"}
    )
    assert identity["email_verified"] is False


_ENTRA_CLAIMS = {"sub": "1", "email": "a@example.com", "xms_edov": True}


@pytest.mark.parametrize("flag", [True, "true", 1, "1"])
def test_normalize_identity_entra_domain_verified_email_counts_as_verified(flag):
    identity = oauth_svc.normalize_identity(
        provider_id="p", claims={**_ENTRA_CLAIMS, "xms_edov": flag}, userinfo={}
    )
    assert identity["email_verified"] is True


@pytest.mark.parametrize(
    ("claims", "userinfo"),
    [
        pytest.param({**_ENTRA_CLAIMS, "xms_edov": False}, {}, id="domain-not-verified"),
        pytest.param({**_ENTRA_CLAIMS, "xms_edov": "0"}, {}, id="domain-not-verified-string"),
        pytest.param({**_ENTRA_CLAIMS, "email_verified": False}, {}, id="explicitly-unverified"),
        pytest.param(
            {"sub": "1", "preferred_username": "a@example.com", "xms_edov": True},
            {},
            id="address-from-another-claim",
        ),
        pytest.param({"sub": "1"}, _ENTRA_CLAIMS, id="unsigned"),
    ],
)
def test_normalize_identity_entra_flag_is_refused(claims, userinfo):
    identity = oauth_svc.normalize_identity(provider_id="p", claims=claims, userinfo=userinfo)
    assert identity["email"] == "a@example.com"
    assert identity["email_verified"] is False


def test_normalize_identity_claims_email_owns_the_verified_flag():
    # The signed claims supplied the email, so a userinfo flag for a different
    # action does not carry over; the paired claims flag does.
    identity = oauth_svc.normalize_identity(
        provider_id="p",
        claims={"sub": "1", "email": "claims@example.com"},
        userinfo={"sub": "1", "email": "info@example.com", "email_verified": True},
    )
    assert identity["email"] == "claims@example.com"
    assert identity["email_verified"] is False
    identity = oauth_svc.normalize_identity(
        provider_id="p",
        claims={"sub": "1", "email": "claims@example.com", "email_verified": True},
        userinfo={"sub": "1", "email": "info@example.com", "email_verified": False},
    )
    assert identity["email_verified"] is True


async def test_fetch_userinfo_emails_list_supply_marks_verified(monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
    )
    data = await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    assert data["email"] == "octo@example.com"
    assert data["email_verified"] is True


async def test_fetch_userinfo_profile_email_verified_when_listed(monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com"},
        emails=[{"email": "Octo@Example.com", "primary": True, "verified": True}],
    )
    data = await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    assert data["email"] == "octo@example.com"
    assert data["email_verified"] is True


async def test_fetch_userinfo_profile_email_unverified_when_not_listed(monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com"},
        emails=[{"email": "other@example.com", "primary": True, "verified": True}],
    )
    data = await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    assert data["email"] == "octo@example.com"
    assert not data.get("email_verified")


async def test_fetch_userinfo_profile_email_without_emails_url_has_no_signal(monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com"},
        emails=None,
    )
    data = await oauth_svc.fetch_userinfo(replace(_github_config(), emails_url=None), {}, "at")
    assert data["email"] == "octo@example.com"
    assert not data.get("email_verified")


_GENERIC = "http://localhost:5173/login?error=sign-in%20failed"


async def _subject_link_exists(subject: str) -> bool:
    async with SessionFactory() as s:
        row = (
            await s.execute(select(OAuthAccount).where(OAuthAccount.subject == subject))
        ).scalar_one_or_none()
        return row is not None


@pytest.mark.parametrize("flag", [False, None], ids=["explicit-unverified", "missing-signal"])
async def test_oauth_unverified_refused_for_existing_account(
    app_client, oauth_on, monkeypatch, flag
):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="v1")
    assert "/oauth/callback?code=" in first.headers["location"]
    before = await _user_count()
    _mock_oauth(monkeypatch, sub="sub-2", email_verified=flag)
    _, resp = await _callback(app_client, monkeypatch, state="v2")
    assert resp.headers["location"] == _GENERIC
    assert await _user_count() == before
    assert not await _subject_link_exists("sub-2")


@pytest.mark.parametrize("flag", [False, None], ids=["explicit-unverified", "missing-signal"])
async def test_oauth_unverified_provisioning_refused(app_client, oauth_on, monkeypatch, flag):
    _mock_oauth(monkeypatch, email="new-nosignal@example.com", email_verified=flag)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="v3")
    assert resp.headers["location"] == _GENERIC
    assert await _user_count() == before


async def test_oauth_unverified_with_registration_disabled_is_generic(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch, email="blocked-new@example.com", email_verified=False)
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="v4")
    assert resp.headers["location"] == _GENERIC
    assert "registration" not in resp.headers["location"]
    assert await _user_count() == before


async def test_oauth_unverified_refusal_charges_budget(app_client, oauth_on, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)
    _mock_oauth(monkeypatch, email="charged-unverified@example.com", email_verified=False)

    async def attempt():
        _, resp = await _callback(app_client, monkeypatch)
        return resp

    await _assert_failure_charged(attempt)


async def test_oauth_verified_cannot_claim_unverified_password_account(
    app_client, oauth_on, monkeypatch
):
    await register_user(app_client, "victim@example.com")
    _mock_oauth(monkeypatch, sub="claimant", email="victim@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="v5")
    assert resp.headers["location"] == _GENERIC
    assert not await _subject_link_exists("claimant")
    login = await app_client.post(
        "/api/v1/auth/login", json={"email": "victim@example.com", "password": "Password123!"}
    )
    assert login.status_code == 200, login.text


async def test_oauth_permissive_unverified_links_existing_account(
    app_client, oauth_on, monkeypatch
):
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", False)
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="v6")
    assert "/oauth/callback?code=" in first.headers["location"]
    before = await _user_count()
    _mock_oauth(monkeypatch, sub="sub-2", email_verified=False)
    _, resp = await _callback(app_client, monkeypatch, state="v7")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before
    assert await _subject_link_exists("sub-2")


async def test_oauth_permissive_verified_claims_unverified_password_account(
    app_client, oauth_on, monkeypatch
):
    await register_user(app_client, "victim2@example.com")
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", False)
    _mock_oauth(monkeypatch, sub="claimant2", email="victim2@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="v8")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _subject_link_exists("claimant2")


async def test_oauth_superadmin_unverified_creates_nothing_verified_creates_superuser(
    app_client, oauth_on, monkeypatch
):
    monkeypatch.setattr(settings, "superadmin_email", "boss@example.com")
    _mock_oauth(monkeypatch, sub="boss-sub", email="boss@example.com", email_verified=False)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="v9")
    assert resp.headers["location"] == _GENERIC
    assert await _user_count() == before
    _mock_oauth(monkeypatch, sub="boss-sub", email="boss@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="v10")
    assert "/oauth/callback?code=" in resp.headers["location"]
    async with SessionFactory() as s:
        boss = (await s.execute(select(User).where(User.email == "boss@example.com"))).scalar_one()
    assert boss.is_superuser is True


async def test_oauth_already_linked_returning_sign_in_with_missing_signal_succeeds(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="v11")
    assert "/oauth/callback?code=" in first.headers["location"]
    before = await _user_count()
    _mock_oauth(monkeypatch, email_verified=None)
    _, second = await _callback(app_client, monkeypatch, state="v12")
    assert "/oauth/callback?code=" in second.headers["location"]
    assert await _user_count() == before


async def test_callback_bad_state_redirects_to_login(app_client, oauth_on):
    resp = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=x&state=bogus", follow_redirects=False
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=")
    _assert_oauth_state_cleared(resp)


async def test_callback_rejects_state_entry_without_verifier(app_client, oauth_on):
    # A verifier-less entry would mint a token POST with no code_verifier, the
    # one request the challenge exists to prevent.
    from src.main import app as fastapi_app

    fastapi_app.state.container.cache.set(
        oauth_svc.STATE_TTL_HINT + "noverifier",
        {"provider": "testidp", "redirect_uri": "http://test/cb"},
    )
    resp = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=authcode&state=noverifier",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=")
    assert httpx.URL(resp.headers["location"]).params["error"] == "invalid or expired state"
    _assert_oauth_state_cleared(resp)


async def test_callback_missing_code_or_state_clears_oauth_state_cookie(app_client, oauth_on):
    resp = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=x", follow_redirects=False
    )
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "missing code or state"
    _assert_oauth_state_cleared(resp)


async def test_callback_provider_mismatch_clears_oauth_state_cookie(app_client, oauth_on):
    from src.main import app as fastapi_app

    fastapi_app.state.container.cache.set(
        oauth_svc.STATE_TTL_HINT + "mismatch-provider",
        {
            "provider": "other-provider",
            "redirect_uri": "http://test/cb",
            "code_verifier": "verifier-abc",
            "nonce": _NONCE,
            "browser_token": _BROWSER_TOKEN,
        },
    )
    resp = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=authcode&state=mismatch-provider",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "invalid or expired state"
    _assert_oauth_state_cleared(resp)


async def test_callback_missing_cookie_rejected_before_exchange(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    calls = []

    async def counting_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        calls.append(code_verifier)
        return {"access_token": "at", "id_token": None}

    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", counting_exchange)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, cookie=None)
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "invalid or expired state"
    assert calls == []
    assert await _user_count() == before
    _assert_oauth_state_cleared(resp)


async def test_callback_wrong_cookie_rejected_before_exchange(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    calls = []

    async def counting_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        calls.append(code_verifier)
        return {"access_token": "at", "id_token": None}

    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", counting_exchange)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, cookie="wrong-token")
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "invalid or expired state"
    assert calls == []
    assert await _user_count() == before
    _assert_oauth_state_cleared(resp)


async def test_callback_non_ascii_cookie_rejected_not_500(app_client, oauth_on, monkeypatch):
    # F1: a non-ASCII cookie value must mismatch on encoded bytes, not raise
    # TypeError out of compare_digest into the 500 handler.
    _mock_oauth(monkeypatch)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, cookie="caf\xe9-token")
    assert resp.status_code == 302, resp.text
    assert httpx.URL(resp.headers["location"]).params["error"] == "invalid or expired state"
    assert await _user_count() == before
    _assert_oauth_state_cleared(resp)


async def test_callback_exchange_failure_clears_oauth_state_cookie(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch)

    async def failing_exchange(provider, doc, *, code, redirect_uri, code_verifier):
        raise oauth_svc.OAuthError("exchange down")

    import src.api.routes.oauth as oauth_routes

    monkeypatch.setattr(oauth_routes, "exchange_code", failing_exchange)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "sign-in failed"
    assert await _user_count() == before
    _assert_oauth_state_cleared(resp)


async def test_callback_issue_tokens_failure_clears_oauth_state_cookie(
    app_client, oauth_on, monkeypatch
):
    from src.services.auth import AuthService

    _mock_oauth(monkeypatch)

    async def failing_issue(self, user, **kwargs):
        raise RuntimeError("issue down")

    monkeypatch.setattr(AuthService, "issue_tokens", failing_issue)
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "sign-in failed"
    _assert_oauth_state_cleared(resp)


async def test_callback_replay_after_success_rejected_and_clears(app_client, oauth_on, monkeypatch):
    _mock_oauth(monkeypatch)
    before = await _user_count()
    _, first = await _callback(app_client, monkeypatch, state="replay-1")
    assert first.status_code == 302, first.text
    assert "/oauth/callback?code=" in first.headers["location"]
    _assert_oauth_state_cleared(first)
    assert await _user_count() == before + 1
    replay = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=authcode&state=replay-1",
        follow_redirects=False,
        headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
    )
    assert replay.status_code == 302
    assert httpx.URL(replay.headers["location"]).params["error"] == "invalid or expired state"
    _assert_oauth_state_cleared(replay)
    assert await _user_count() == before + 1


async def test_callback_failure_log_is_control_free(app_client, oauth_on, caplog):
    # Starlette percent-decodes the path param, so CR/LF/ESC survive into
    # provider_id and into the OAuthError text the callback logs. The warning
    # must leave no Cc control behind (log forging / ANSI injection).
    from src.main import app as fastapi_app

    provider_id = "bad\r\nidp\x1b[31m"
    fastapi_app.state.container.cache.set(
        oauth_svc.STATE_TTL_HINT + "s-forged",
        {
            "provider": provider_id,
            "redirect_uri": "http://test/cb",
            "code_verifier": "v",
            "nonce": _NONCE,
            "browser_token": _BROWSER_TOKEN,
        },
    )
    with caplog.at_level(logging.WARNING, logger="src.api.routes.oauth"):
        resp = await app_client.get(
            f"/api/v1/auth/oauth/{quote(provider_id)}/callback?code=x&state=s-forged",
            follow_redirects=False,
            headers={"Cookie": f"oauth_state={_BROWSER_TOKEN}"},
        )
    assert resp.status_code == 302
    assert httpx.URL(resp.headers["location"]).params["error"] == "sign-in failed"
    _assert_oauth_state_cleared(resp)
    record = next(r for r in caplog.records if "oauth callback failed" in r.getMessage())
    text = record.getMessage()
    for control in ("\r", "\n", "\x1b", "\x7f"):
        assert control not in text
    # exc content survives flattened: unknown-provider echo + the full flattened id
    # (CR and LF each collapse to their own space; ESC becomes the space before [31m).
    assert "unknown oauth provider" in text
    assert "bad  idp [31m" in text


async def test_register_blocked_when_disabled(app_client, monkeypatch):
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    try:
        resp = await app_client.post(
            "/api/v1/auth/register",
            json={
                "email": "n@n.com",
                "password": "Password123!",
                "first_name": "N",
                "last_name": "N",
            },
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "registration is disabled"
    finally:
        monkeypatch.setattr(settings, "auth_allow_registration", True)


async def test_password_login_blocked_when_disabled(app_client, monkeypatch):
    await register_user(app_client, "pw@example.com")
    monkeypatch.setattr(settings, "auth_password_enabled", False)
    try:
        resp = await app_client.post(
            "/api/v1/auth/login", json={"email": "pw@example.com", "password": "Password123!"}
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "password login is disabled"
    finally:
        monkeypatch.setattr(settings, "auth_password_enabled", True)


async def test_password_reset_blocked_when_password_disabled(app_client, monkeypatch):
    await register_user(app_client, "nopw@example.com")
    monkeypatch.setattr(settings, "auth_password_enabled", False)
    try:
        resp = await app_client.post(
            "/api/v1/auth/forgot-password", json={"email": "nopw@example.com"}
        )
        assert resp.status_code == 202  # shape kept, no token minted
        resp = await app_client.post(
            "/api/v1/auth/reset-password",
            json={"token": "bogus", "new_password": "NewPassword123!"},
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "password login is disabled"
    finally:
        monkeypatch.setattr(settings, "auth_password_enabled", True)


# A GitHub account with a private address: /user answers, with a null email.
_PRIVATE_GITHUB_USER = {"id": 4242, "login": "octocat", "email": None}


def _github_config() -> oauth_svc.ProviderConfig:
    return oauth_svc.ProviderConfig(
        id="github",
        display_name="GitHub",
        client_id="cid",
        client_secret="csecret",
        scopes="read:user user:email",
        userinfo_url="https://api.github.com/user",
        emails_url="https://api.github.com/user/emails",
    )


def test_failure_detail_without_a_response():
    """The no-response half of the helper: DNS, timeout and TLS failures never
    reach it through the other tests, which all drive a synthetic HTTPStatusError."""
    assert oauth_svc._failure_detail(httpx.ConnectError("boom")) == "ConnectError"


async def test_emails_404_scope_hint_survives_a_reworded_failure_detail(monkeypatch):
    """The 404 branch keys off the status, not off _failure_detail's wording."""
    _fake_httpx(monkeypatch, user=_PRIVATE_GITHUB_USER, emails=[], emails_status=404)
    monkeypatch.setattr(oauth_svc, "_failure_detail", lambda exc: "status 404, not found")
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    msg = str(err.value)
    assert "https://api.github.com/user/emails" in msg
    assert "user:email" in msg  # the scope hint still fires


async def test_exchange_failure_names_the_upstream_status(monkeypatch):
    _fake_httpx(monkeypatch, user={}, emails=[], token_status=400)
    cfg = replace(_github_config(), token_url="https://github.com/login/oauth/access_token")
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc.exchange_code(
            cfg, {}, code="c", redirect_uri="http://app.test/cb", code_verifier="verifier-abc"
        )
    msg = str(err.value)
    assert "code exchange failed" in msg
    assert "400" in msg  # expired code, clock skew or a wrong secret all land here


async def test_discovery_failure_names_the_upstream_status(monkeypatch):
    _fake_httpx(monkeypatch, user={}, emails=[], discovery_status=503)
    cfg = replace(_github_config(), discovery_url="https://github.com/.well-known/x", issuer=None)
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc._discovery(cfg, oauth_svc.TtlCache())
    msg = str(err.value)
    assert "could not load discovery document" in msg and "github" in msg
    assert "503" in msg


async def test_emails_404_names_the_endpoint_and_the_missing_scope(monkeypatch):
    _fake_httpx(monkeypatch, user=_PRIVATE_GITHUB_USER, emails=[], emails_status=404)
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    msg = str(err.value)
    assert "could not fetch user info" not in msg  # separable from a /user fault
    assert "github" in msg and "https://api.github.com/user/emails" in msg
    assert "404" in msg and "user:email" in msg


async def test_emails_500_is_not_reported_as_a_scope_problem(monkeypatch):
    _fake_httpx(monkeypatch, user=_PRIVATE_GITHUB_USER, emails=[], emails_status=500)
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    msg = str(err.value)
    assert "https://api.github.com/user/emails" in msg and "500" in msg
    assert "scope" not in msg


async def test_userinfo_failure_names_the_userinfo_endpoint(monkeypatch):
    _fake_httpx(monkeypatch, user={}, emails=[], user_status=500)
    with pytest.raises(oauth_svc.OAuthError) as err:
        await oauth_svc.fetch_userinfo(_github_config(), {}, "at")
    msg = str(err.value)
    assert "https://api.github.com/user" in msg and "500" in msg
    assert "/user/emails" not in msg


async def test_github_callback_uses_emails_endpoint_when_profile_email_null(
    app_client, github_on, monkeypatch
):
    calls = _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None, "name": "The Octocat"},
        emails=[
            {"email": "alt@example.com", "primary": False, "verified": True},
            {"email": "Octo@Example.com", "primary": True, "verified": True},
        ],
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g1", provider="github")
    assert resp.status_code == 302
    assert "https://api.github.com/user/emails" in calls
    assert await _user_count() == before + 1
    tokens = await app_client.post(
        "/api/v1/auth/oauth/token", json={"code": resp.headers["location"].split("code=")[1]}
    )
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(tokens.json()))
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "octo@example.com"  # primary, lowercased
    async with SessionFactory() as s:
        link = (
            await s.execute(select(OAuthAccount).where(OAuthAccount.provider == "github"))
        ).scalar_one()
    assert link.subject == "4242"  # numeric account id, not the login


async def test_github_refuses_unverified_email(app_client, github_on, monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": False}],
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g2", provider="github")
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


@pytest.mark.parametrize(
    ("payload", "status", "expected"),
    [
        # Payload is not a list: the guard returns "" instead of iterating
        # a non-iterable body into a TypeError.
        (None, 200, ""),
        # Provider errored: raise_for_status() propagates out of the helper.
        ({"message": "server error"}, 502, httpx.HTTPStatusError),
        # Several verified addresses, none primary: the provider's list order decides.
        (
            [
                {"email": "first@example.com", "primary": False, "verified": True},
                {"email": "second@example.com", "primary": False, "verified": True},
            ],
            200,
            "first@example.com",
        ),
    ],
    ids=["non-list-payload", "raise-for-status", "no-primary"],
)
async def test_verified_email_edge_branches(payload, status, expected):
    """The three _verified_email arms the callback tests never reach."""
    client = _EmailsClient(payload, status)
    if isinstance(expected, type):
        with pytest.raises(expected):
            await oauth_svc._verified_email(client, "https://api.github.com/user/emails", {})
    else:
        got = await oauth_svc._verified_email(client, "https://api.github.com/user/emails", {})
        assert got == expected


async def _github_sign_in(app_client, monkeypatch, *, user, emails, state):
    """One GitHub callback round-trip: (requested URLs, response, user count before)."""
    calls = _fake_httpx(monkeypatch, user=user, emails=emails)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state=state, provider="github")
    return calls, resp, before


async def _account_email(app_client, resp):
    tokens = await app_client.post(
        "/api/v1/auth/oauth/token", json={"code": resp.headers["location"].split("code=")[1]}
    )
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(tokens.json()))
    assert me.status_code == 200, me.text
    return me.json()["email"]


@pytest.fixture
def github_with_emails_url(monkeypatch):
    """github_on, but with emails_url pointed at an operator-chosen URL."""

    def _set(url: str) -> None:
        monkeypatch.setattr(
            settings, "oauth_providers", json.dumps([{**GITHUB, "emails_url": url}])
        )
        monkeypatch.setattr(settings, "auth_allow_registration", True)
        monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)

    _set(GITHUB["emails_url"])
    yield _set
    monkeypatch.setattr(settings, "oauth_providers", "")
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", True)


# A provider that serialises the flag as a non-empty string is not thereby
# claiming verification: only an affirmative value counts, everything else is
# refused so an unverified address is never taken.
async def test_github_refuses_string_false_verified(app_client, github_on, monkeypatch):
    _, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": "false"}],
        state="gsf",
    )
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


@pytest.mark.parametrize("flag", [True, 1, "1", "true", "TRUE", "True", "yes", "Yes", " true "])
async def test_verified_flag_accepts_affirmative_serialisations(
    app_client, github_on, monkeypatch, flag
):
    _, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": flag}],
        state="gok",
    )
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1


@pytest.mark.parametrize("flag", [False, "false", "False", "FALSE", 0, "0", "no", "No", "", None])
async def test_verified_flag_refuses_every_other_value(app_client, github_on, monkeypatch, flag):
    _, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": flag}],
        state="gno",
    )
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


async def test_verified_flag_refuses_when_key_absent(app_client, github_on, monkeypatch):
    _, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True}],
        state="gabs",
    )
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


async def test_github_ignores_string_false_primary(app_client, github_on, monkeypatch):
    _, resp, _ = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[
            {"email": "octo@example.com", "primary": "false", "verified": True},
            {"email": "Alt@Example.com", "primary": True, "verified": True},
        ],
        state="gp",
    )
    assert await _account_email(app_client, resp) == "alt@example.com"


async def test_github_whitespace_profile_email_falls_back_to_emails_endpoint(
    app_client, github_on, monkeypatch
):
    calls, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "  ", "name": "The Octocat"},
        emails=[{"email": " Octo@Example.com ", "primary": True, "verified": True}],
        state="gws",
    )
    assert "https://api.github.com/user/emails" in calls
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _account_email(app_client, resp) == "octo@example.com"
    assert await _user_count() == before + 1


async def test_github_refuses_whitespace_only_email(app_client, github_on, monkeypatch):
    _, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": " "},
        emails=[{"email": "  ", "primary": True, "verified": True}],
        state="gwo",
    )
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


@pytest.mark.parametrize(
    "url",
    [
        "https://api.github.com.evil.com/user/emails",
        "https://api.github.com@evil.com/user/emails",
    ],
)
async def test_emails_url_off_provider_host_is_refused(
    app_client, github_with_emails_url, monkeypatch, url
):
    github_with_emails_url(url)
    # emails=None raises if /emails is hit at all, so the call list is the proof
    # of whether the bearer token left the process.
    calls, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=None,
        state="gx",
    )
    assert not [c for c in calls if "evil.com" in c]
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


async def test_emails_url_on_non_default_port_of_config_host_passes(
    app_client, github_with_emails_url, monkeypatch
):
    # hostname ignores the port, so a provider on :8443 is still its own host.
    github_with_emails_url("https://api.github.com:8443/user/emails")
    calls, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
        state="gport",
    )
    assert "https://api.github.com:8443/user/emails" in calls
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1


async def test_emails_url_of_wrong_type_is_refused(app_client, github_with_emails_url, monkeypatch):
    # A number in the config must not reach urlsplit() as a 500.
    github_with_emails_url(123)
    calls, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=None,
        state="gtype",
    )
    assert not [c for c in calls if c.endswith("/emails")]
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


def test_untrusted_emails_urls_reports_bad_config_at_boot(github_with_emails_url):
    github_with_emails_url("https://api.github.com.evil.com/user/emails")
    assert oauth_svc.untrusted_emails_urls() == ["github"]
    github_with_emails_url("https://api.github.com/user/emails")
    assert oauth_svc.untrusted_emails_urls() == []


async def test_discovery_doc_endpoint_anchors_emails_url(app_client, oidc_on, monkeypatch):
    # emails_url sits on userinfo.idp.example, which the config never names; the
    # discovery document does, via its token endpoint.
    oidc_on("https://userinfo.idp.example/user/emails")
    _mock_discovery(
        monkeypatch,
        {
            "authorization_endpoint": "https://idp.example/authorize",
            "token_endpoint": "https://userinfo.idp.example/token",
            "userinfo_endpoint": "https://idp.example/userinfo",
        },
    )
    calls = _fake_httpx(
        monkeypatch,
        user={"id": 4242, "sub": "4242", "email": None},
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
    )
    _, resp = await _callback(app_client, monkeypatch, state="o1", provider="oidcidp")
    assert "https://userinfo.idp.example/user/emails" in calls
    assert "/oauth/callback?code=" in resp.headers["location"]


async def test_discovery_doc_anchors_cross_host_userinfo_endpoint(app_client, oidc_on, monkeypatch):
    # Google serves userinfo from openidconnect.googleapis.com and Entra from
    # graph.microsoft.com, hosts their issuer never names: the document comes from
    # the operator's own https config, so the endpoints it states are anchors too.
    oidc_on("")
    _mock_discovery(
        monkeypatch,
        {
            "authorization_endpoint": "https://idp.example/authorize",
            "token_endpoint": "https://idp.example/token",
            "userinfo_endpoint": "https://userinfo.idp.example/userinfo",
        },
    )
    calls = _fake_httpx(
        monkeypatch,
        user={
            "id": 4242,
            "sub": "4242",
            "email": "octo@example.com",
            "email_verified": True,
            "name": "Octo",
        },
        emails=None,
    )
    _, resp = await _callback(app_client, monkeypatch, state="o2", provider="oidcidp")
    assert "https://userinfo.idp.example/userinfo" in calls
    assert await _account_email(app_client, resp) == "octo@example.com"


async def test_discovery_over_plain_http_is_refused(monkeypatch):
    # A forged document is what could name a third party's endpoints, so one is
    # never fetched over plaintext: no request leaves the process at all.
    calls = _fake_httpx(monkeypatch, user={}, emails=[])
    cfg = oauth_svc.ProviderConfig(
        id="oidcidp",
        display_name="OIDC IdP",
        client_id="cid",
        client_secret="csecret",
        discovery_url="http://idp.example/.well-known/openid-configuration",
    )
    with pytest.raises(oauth_svc.OAuthError, match="must be https"):
        await oauth_svc._discovery(cfg, oauth_svc.TtlCache())
    assert calls == []


async def test_plaintext_token_endpoint_is_refused(monkeypatch):
    # client_secret is posted to the token endpoint, so it is origin-checked like
    # the bearer ones. The config is the trust root, so the host rule cannot bite
    # here; the scheme rule is what refuses a plaintext secret.
    calls = _fake_httpx(monkeypatch, user={}, emails=[])
    provider = oauth_svc.ProviderConfig(
        id="oidcidp",
        display_name="OIDC IdP",
        client_id="cid",
        client_secret="csecret",
        discovery_url="https://idp.example/.well-known/openid-configuration",
    )
    with pytest.raises(oauth_svc.OAuthError, match="token endpoint"):
        await oauth_svc.exchange_code(
            provider,
            {"token_endpoint": "http://idp.example/token"},
            code="c",
            redirect_uri="http://app.test/cb",
            code_verifier="verifier-abc",
        )
    assert calls == []
    # Control: the same endpoint over https is posted to.
    ok = await oauth_svc.exchange_code(
        provider,
        {"token_endpoint": "https://idp.example/token"},
        code="c",
        redirect_uri="http://app.test/cb",
        code_verifier="verifier-abc",
    )
    assert ok["access_token"] == "at" and calls == ["https://idp.example/token"]


async def test_plaintext_userinfo_endpoint_is_refused(app_client, oidc_on, monkeypatch):
    # The bearer never leaves over plaintext either, config-named host or not.
    oidc_on("")
    _mock_discovery(
        monkeypatch,
        {
            "authorization_endpoint": "https://idp.example/authorize",
            "token_endpoint": "https://idp.example/token",
            "userinfo_endpoint": "http://idp.example/userinfo",
        },
    )
    calls = _fake_httpx(monkeypatch, user={"sub": "1", "email": "octo@example.com"}, emails=None)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="o3", provider="oidcidp")
    assert not [c for c in calls if c.startswith("http://")]
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


def test_boot_check_is_config_only_and_may_be_conservative(oidc_on):
    # The document cannot be fetched at boot, so a doc-anchored emails_url is
    # named there and accepted at the callback; main.py says "may fail".
    oidc_on("https://userinfo.idp.example/user/emails")
    assert oauth_svc.untrusted_emails_urls() == ["oidcidp"]


def test_untrusted_emails_urls_skips_entries_that_cannot_be_selected(monkeypatch):
    # get_provider() matches a raw id against a route string, so a numeric id and
    # a non-dict entry are not providers at all and are not reported as broken.
    monkeypatch.setattr(
        settings,
        "oauth_providers",
        json.dumps(
            [
                {"id": 123, "emails_url": "https://api.github.com.evil.com/user/emails"},
                "not-a-dict",
            ]
        ),
    )
    assert oauth_svc.untrusted_emails_urls() == []


async def test_non_string_provider_email_is_refused(app_client, github_on, monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=[{"email": ["octo@example.com"], "primary": True, "verified": True}],
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g6", provider="github")
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


async def test_emails_url_plain_http_is_refused(app_client, github_with_emails_url, monkeypatch):
    github_with_emails_url("http://api.github.com/user/emails")
    calls, resp, before = await _github_sign_in(
        app_client,
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": None},
        emails=None,
        state="ghttp",
    )
    assert not [c for c in calls if c.endswith("/emails")]
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=sign-in%20failed")
    assert await _user_count() == before


async def test_github_public_email_verified_in_emails_list_signs_in(
    app_client, github_on, monkeypatch
):
    # Profile email wins as the selected address; the email list is still
    # consulted, only to establish that the selected address is verified.
    calls = _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com", "name": "The Octocat"},
        emails=[
            {"email": "octo@example.com", "primary": False, "verified": True},
            {"email": "primary@example.com", "primary": True, "verified": True},
        ],
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g3", provider="github")
    assert resp.status_code == 302
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert [c for c in calls if c.endswith("/emails")]
    assert await _user_count() == before + 1
    assert await _account_email(app_client, resp) == "octo@example.com"


async def test_github_public_email_not_verified_in_emails_list_is_refused(
    app_client, github_on, monkeypatch
):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com", "name": "The Octocat"},
        emails=[
            {"email": "octo@example.com", "primary": True, "verified": False},
            {"email": "other@example.com", "primary": False, "verified": True},
        ],
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g3b", provider="github")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert await _user_count() == before


async def test_github_public_email_without_emails_url_refused_strict_allowed_permissive(
    app_client, github_on, monkeypatch
):
    # No emails_url: no verified signal can be established for a profile
    # email, so strict refuses and the permissive value restores sign-in.
    monkeypatch.setattr(
        settings,
        "oauth_providers",
        json.dumps([{k: v for k, v in GITHUB.items() if k != "emails_url"}]),
    )
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com", "name": "The Octocat"},
        emails=None,
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch, state="g3c", provider="github")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert await _user_count() == before
    monkeypatch.setattr(settings, "oauth_auto_link_verified_email_only", False)
    _, resp = await _callback(app_client, monkeypatch, state="g3d", provider="github")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1


async def test_github_subject_is_numeric_account_id(app_client, github_on, monkeypatch):
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octocat", "email": "octo@example.com"},
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
    )
    _, first = await _callback(app_client, monkeypatch, state="g4", provider="github")
    assert first.status_code == 302
    # Renamed account: same numeric id, different login and email, same user.
    _fake_httpx(
        monkeypatch,
        user={"id": 4242, "login": "octo-renamed", "email": "renamed@example.com"},
        emails=[{"email": "renamed@example.com", "primary": True, "verified": True}],
    )
    before = await _user_count()
    _, second = await _callback(app_client, monkeypatch, state="g5", provider="github")
    assert second.status_code == 302
    assert await _user_count() == before


async def test_oauth_error_redirect_allowlisted(app_client, oauth_on):
    resp = await app_client.get(
        "/api/v1/auth/oauth/testidp/callback?code=x&state=bogus", follow_redirects=False
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://localhost:5173/login?error=")


# --- #1868 per-provider restrictions, allow_signup, and claim support ---


def _policy_provider(**overrides):
    fields = {
        "id": "testidp",
        "display_name": "Test IdP",
        "client_id": "cid",
        "client_secret": "csecret",
        "userinfo_url": "https://idp.example/userinfo",
    }
    fields.update(overrides)
    return oauth_svc.ProviderConfig(**fields)


def _identity(email="sso@example.com", hd=None, tid=None, subject="sub-1"):
    return {
        "provider": "testidp",
        "subject": subject,
        "email": email,
        "hd": hd,
        "tid": tid,
        "display_name": None,
        "first_name": None,
        "last_name": None,
    }


def _set_provider_entry(monkeypatch, **overrides):
    entry = {**PROVIDERS[0], **overrides}
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([entry]))
    return entry


def _swap_recording_bus(monkeypatch):
    from src.main import app as fastapi_app
    from tests.bus_doubles import RecordingBus

    bus = RecordingBus()
    monkeypatch.setattr(fastapi_app.state.container, "bus", bus)
    return bus


def _rejection_audits(bus):
    return [
        payload
        for payload, _corr, _transient in bus.audit()
        if payload.get("action") in ("user.oauth_sign_in_rejected", "user.oauth_sign_in_failed")
    ]


def _assert_no_allowlist_leak(bus, *values):
    audits = _rejection_audits(bus)
    assert audits, "expected a rejection audit"
    blob = json.dumps(audits)
    for value in values:
        assert value not in blob


async def _assert_charged_exactly_once(attempt):
    """Budget is 2: 302, 302, 429 proves each of the first two attempts
    charged exactly once (zero would leave the third at 302, twice would
    put the second at 429)."""
    first = await attempt()
    assert first.status_code == 302, first.text
    second = await attempt()
    assert second.status_code == 302, second.text
    third = await attempt()
    assert third.status_code == 429, third.text
    assert "Retry-After" in third.headers


def test_normalize_preferred_username_then_upn_fallback():
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "preferred_username": " User@Contoso.com ", "upn": "other@contoso.com"},
        userinfo={},
    )
    assert got["email"] == "user@contoso.com"
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "upn": "Second@Contoso.com"},
        userinfo={},
    )
    assert got["email"] == "second@contoso.com"
    # An email already present always wins over both fallbacks.
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "email": "Real@Example.com", "preferred_username": "p@contoso.com"},
        userinfo={"preferred_username": "q@contoso.com"},
    )
    assert got["email"] == "real@example.com"
    for claims in (
        {"sub": "1"},
        {"sub": "1", "preferred_username": "no-at-sign"},
        {"sub": "1", "preferred_username": "  ", "upn": 123},
        {"sub": "1", "preferred_username": "", "upn": "still-no-at"},
    ):
        with pytest.raises(oauth_svc.OAuthError) as excinfo:
            oauth_svc.normalize_identity(provider_id="entra", claims=claims, userinfo={})
        assert excinfo.value.code == "oauth_email_missing"


def test_normalize_hd_tid_claim_precedence_and_types():
    # hd: signed claim wins; profile hd is the fallback only when the signed
    # claims carry no hd key at all.
    got = oauth_svc.normalize_identity(
        provider_id="google",
        claims={"sub": "1", "email": "a@example.com", "hd": " Signed.Example "},
        userinfo={"hd": "profile.example"},
    )
    assert got["hd"] == "signed.example"
    got = oauth_svc.normalize_identity(
        provider_id="google",
        claims={"sub": "1", "email": "a@example.com"},
        userinfo={"hd": "Profile.Example"},
    )
    assert got["hd"] == "profile.example"
    # F7 pinned: a present-but-non-string signed hd governs and yields None;
    # it does not fall back to the profile hd.
    got = oauth_svc.normalize_identity(
        provider_id="google",
        claims={"sub": "1", "email": "a@example.com", "hd": 123},
        userinfo={"hd": "profile.example"},
    )
    assert got["hd"] is None
    # tid: signed claims only; a profile tid never substitutes, non-string is None.
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "email": "a@example.com", "tid": " Tenant-1 "},
        userinfo={"tid": "profile-tenant"},
    )
    assert got["tid"] == "tenant-1"
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "email": "a@example.com"},
        userinfo={"tid": "profile-tenant"},
    )
    assert got["tid"] is None
    got = oauth_svc.normalize_identity(
        provider_id="entra",
        claims={"sub": "1", "email": "a@example.com", "tid": 42},
        userinfo={},
    )
    assert got["tid"] is None


def test_provider_restriction_failure_categories_and_order():
    provider = _policy_provider(
        allowed_email_domains=("example.com",),
        allowed_hd=("good-hd.example",),
        allowed_tids=("good-tid",),
        allowed_github_orgs=("acme",),
        orgs_url="https://idp.example/user/orgs",
    )
    # First failure wins, in domain -> hd -> tid -> org order.
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(email="x@bad.example", hd="bad", tid="bad"), ("other",)
        )
        == "domain"
    )
    # A subdomain does not match a listed parent domain.
    assert (
        oauth_svc.provider_restriction_failure(
            provider,
            _identity(email="x@sub.example.com", hd="good-hd.example", tid="good-tid"),
            ("acme",),
        )
        == "domain"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd="bad-hd.example", tid="bad"), ("other",)
        )
        == "hd"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd=None, tid="good-tid"), ("acme",)
        )
        == "hd"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd="good-hd.example", tid="bad-tid"), ("other",)
        )
        == "tid"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd="good-hd.example", tid=None), ("acme",)
        )
        == "tid"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd="GOOD-HD.EXAMPLE", tid="Good-Tid"), ("other",)
        )
        == "org"
    )
    assert (
        oauth_svc.provider_restriction_failure(
            provider, _identity(hd="good-hd.example", tid="good-tid"), ("ACME",)
        )
        is None
    )
    # No restrictions configured: anything passes.
    assert oauth_svc.provider_restriction_failure(_policy_provider(), _identity(), None) is None


def test_provider_restriction_org_sentinel_contract():
    # F2 pinned contract: org_logins defaults to the unchecked sentinel,
    # which skips the org check (the callback's local phase, before any
    # fetch). Passing None means a check was required (orgs_url set and
    # allowed_github_orgs non-empty on a validated provider) but no logins
    # were obtained, so it fails closed as "org"; an empty collection
    # likewise fails. No allowed_github_orgs means no org check at all.
    provider = _policy_provider(
        allowed_github_orgs=("acme",), orgs_url="https://idp.example/user/orgs"
    )
    assert oauth_svc.provider_restriction_failure(provider, _identity()) is None
    assert oauth_svc.provider_restriction_failure(provider, _identity(), None) == "org"
    assert oauth_svc.provider_restriction_failure(provider, _identity(), ()) == "org"
    assert oauth_svc.provider_restriction_failure(provider, _identity(), ("acme",)) is None
    unrestricted = _policy_provider(orgs_url="https://idp.example/user/orgs")
    assert oauth_svc.provider_restriction_failure(unrestricted, _identity(), None) is None


def test_validated_providers_policy_keys_normalized_and_allow_signup(monkeypatch):
    entry = _valid_entry(
        "pol",
        allowed_email_domains=[" @Example.COM ", "example.com", "Other.Example."],
        allowed_hd=["@HD.Example"],
        allowed_tids=[" T1 ", "t1"],
        allowed_github_orgs=["AcMe"],
        orgs_url=" https://idp.example/user/orgs ",
        allow_signup=False,
    )
    plain = _valid_entry("plain")
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([entry, plain]))
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert rejections == []
    pol = oauth_svc.get_provider("pol")
    assert pol.allowed_email_domains == ("example.com", "other.example")
    assert pol.allowed_hd == ("hd.example",)
    assert pol.allowed_tids == ("t1",)
    assert pol.allowed_github_orgs == ("acme",)
    assert pol.orgs_url == "https://idp.example/user/orgs"
    assert pol.allow_signup is False
    assert oauth_svc.get_provider("plain").allow_signup is None
    assert oauth_svc.get_provider("plain").allowed_email_domains == ()


def test_validated_providers_rejects_wrongly_shaped_policy_keys(monkeypatch):
    bad_cases = [
        ("bad-domains-str", {"allowed_email_domains": "example.com"}, "allowed_email_domains"),
        ("bad-domains-int", {"allowed_email_domains": [123]}, "allowed_email_domains"),
        ("bad-hd-blank", {"allowed_hd": ["  "]}, "allowed_hd"),
        ("bad-tid-str", {"allowed_tids": "tid-1"}, "allowed_tids"),
        ("bad-signup-str", {"allow_signup": "false"}, "allow_signup"),
        ("bad-signup-int", {"allow_signup": 1}, "allow_signup"),
        ("bad-signup-null", {"allow_signup": None}, "allow_signup"),
        (
            "bad-orgs-no-url",
            {"allowed_github_orgs": ["acme"]},
            "allowed_github_orgs",
        ),
        (
            "bad-orgs-url-scheme",
            {"allowed_github_orgs": ["acme"], "orgs_url": "http://idp.example/orgs"},
            "orgs_url",
        ),
    ]
    entries = [_valid_entry("good")]
    entries += [_valid_entry(pid, **overrides) for pid, overrides, _key in bad_cases]
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(entries))
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert [p.id for p in valid] == ["good"]
    assert len(rejections) == len(bad_cases)
    joined = "\n".join(rejections)
    assert _SENTINEL not in joined
    for pid, _overrides, key in bad_cases:
        assert pid in joined
        assert key in joined


def test_validated_providers_rejects_restrictions_that_normalize_to_empty(monkeypatch):
    # #2034 (PR #2032 R1): a non-empty restriction list whose entries all
    # normalize away ('@', '.', whitespace around them) must reject the
    # entry instead of silently becoming unrestricted. Explicit [] is
    # different: spec edge case "empty-list values behave as absent" and
    # .env.example ("absent or empty means unrestricted") keep it valid.
    bad_cases = [
        ("empty-at-domains", {"allowed_email_domains": ["@"]}, "allowed_email_domains"),
        ("empty-dot-domains", {"allowed_email_domains": ["."]}, "allowed_email_domains"),
        ("empty-space-at-domains", {"allowed_email_domains": [" @ "]}, "allowed_email_domains"),
        ("empty-at-hd", {"allowed_hd": ["@"]}, "allowed_hd"),
        ("empty-at-space-hd", {"allowed_hd": [" @ "]}, "allowed_hd"),
        (
            "bad-orgs-blank-url",
            {"allowed_github_orgs": ["acme"], "orgs_url": "   "},
            "allowed_github_orgs",
        ),
    ]
    entries = [_valid_entry("good")]
    entries += [_valid_entry(pid, **overrides) for pid, overrides, _key in bad_cases]
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(entries))
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert [p.id for p in valid] == ["good"]
    assert len(rejections) == len(bad_cases)
    joined = "\n".join(rejections)
    assert _SENTINEL not in joined
    for pid, _overrides, key in bad_cases:
        assert pid in joined
        assert key in joined


def test_validated_providers_mixed_and_empty_restriction_entries_valid(monkeypatch):
    # Mixed entries: entries that normalize away are dropped, the rest keep
    # the provider restricted. Absent keys and explicit [] are unrestricted
    # by design (spec: empty-list values behave as absent). allowed_tids and
    # allowed_github_orgs keep strip/lower cleaning only, so '@' stays a
    # non-empty (fail-closed) value; no new normalization is invented here.
    entries = [
        _valid_entry(
            "mixed",
            allowed_email_domains=["@", "example.com"],
            allowed_hd=[" @ ", "hd.example"],
        ),
        _valid_entry(
            "empty-lists",
            allowed_email_domains=[],
            allowed_hd=[],
            allowed_tids=[],
            allowed_github_orgs=[],
        ),
        _valid_entry("blank-orgs-url-only", orgs_url="   "),
        _valid_entry("tid-at", allowed_tids=["@"]),
        _valid_entry(
            "org-at",
            allowed_github_orgs=["@"],
            orgs_url="https://idp.example/user/orgs",
        ),
        _valid_entry("plain"),
    ]
    monkeypatch.setattr(settings, "oauth_providers", json.dumps(entries))
    valid, rejections = oauth_svc.validated_oauth_providers()
    assert rejections == []
    assert [p.id for p in valid] == [e["id"] for e in entries]
    mixed = oauth_svc.get_provider("mixed")
    assert mixed.allowed_email_domains == ("example.com",)
    assert mixed.allowed_hd == ("hd.example",)
    empty = oauth_svc.get_provider("empty-lists")
    assert empty.allowed_email_domains == ()
    assert empty.allowed_hd == ()
    assert empty.allowed_tids == ()
    assert empty.allowed_github_orgs == ()
    assert oauth_svc.get_provider("blank-orgs-url-only").orgs_url is None
    assert oauth_svc.get_provider("tid-at").allowed_tids == ("@",)
    assert oauth_svc.get_provider("org-at").allowed_github_orgs == ("@",)
    plain = oauth_svc.get_provider("plain")
    assert plain.allowed_email_domains == ()
    assert plain.allowed_hd == ()


class _OrgsClient:
    """Callable-handler httpx stand-in for direct fetch_org_logins tests."""

    def __init__(self, handler):
        self._handler = handler
        self.calls: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, **kwargs):
        self.calls.append((url, dict(headers or {})))
        return self._handler(url, len(self.calls) - 1)


def _github_policy_provider(**overrides):
    fields = {
        "id": "github",
        "display_name": "GitHub",
        "client_id": "cid",
        "client_secret": "csecret",
        "userinfo_url": "https://api.github.com/user",
        "orgs_url": "https://api.github.com/user/orgs",
        "allowed_github_orgs": ("acme",),
    }
    fields.update(overrides)
    return oauth_svc.ProviderConfig(**fields)


def _orgs_client(monkeypatch, handler):
    client = _OrgsClient(handler)
    monkeypatch.setattr(oauth_svc.httpx, "AsyncClient", lambda *a, **k: client)
    return client


async def test_fetch_org_logins_bearer_pagination_and_junk(monkeypatch):
    def handler(url, idx):
        if idx == 0:
            return _Resp(
                [{"login": " Other "}, {"login": 123}, {"nope": 1}, {"login": "  "}],
                url,
                headers={
                    "Link": '<https://api.github.com/user/orgs?page=2>; rel="next", '
                    '<https://api.github.com/user/orgs?page=9>; rel="last"'
                },
            )
        return _Resp([{"login": "ACME"}], url)

    client = _orgs_client(monkeypatch, handler)
    got = await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "token-abc")
    assert got == ("other", "acme")
    assert [u for u, _h in client.calls] == [
        "https://api.github.com/user/orgs",
        "https://api.github.com/user/orgs?page=2",
    ]
    assert all(h.get("Authorization") == "Bearer token-abc" for _u, h in client.calls)


async def test_fetch_org_logins_failures_fail_closed(monkeypatch):
    # Non-list body.
    _orgs_client(monkeypatch, lambda url, idx: _Resp({"login": "acme"}, url))
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "t")
    assert excinfo.value.code == "oauth_provider_invalid_response"

    # HTTP 403 (for example a token without the org scope).
    _orgs_client(monkeypatch, lambda url, idx: _Resp({"message": "forbidden"}, url, status=403))
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "t")
    assert excinfo.value.code == "oauth_provider_unreachable"

    # Untrusted first URL: refused before any request, bearer never sent.
    client = _orgs_client(monkeypatch, lambda url, idx: _Resp([], url))
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(
            _github_policy_provider(orgs_url="https://evil.example/orgs"), {}, "t"
        )
    assert excinfo.value.code == "oauth_provider_misconfigured"
    assert client.calls == []

    # Off-host next hop: refused, the evil URL is never requested.
    def off_host(url, idx):
        return _Resp(
            [{"login": "other"}],
            url,
            headers={"Link": '<https://evil.example/orgs?page=2>; rel="next"'},
        )

    client = _orgs_client(monkeypatch, off_host)
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "t")
    assert excinfo.value.code == "oauth_provider_misconfigured"
    assert [u for u, _h in client.calls] == ["https://api.github.com/user/orgs"]

    # Repeated next URL: cycle guard fails closed instead of looping.
    def cycle(url, idx):
        nxt = "https://api.github.com/user/orgs?page=2"
        return _Resp([{"login": "other"}], url, headers={"Link": f'<{nxt}>; rel="next"'})

    client = _orgs_client(monkeypatch, cycle)
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "t")
    assert excinfo.value.code == "oauth_provider_invalid_response"
    assert len(client.calls) == 2

    # Endless distinct next URLs: the page cap fails closed after 10 pages.
    def endless(url, idx):
        nxt = f"https://api.github.com/user/orgs?page={idx + 2}"
        return _Resp([{"login": "other"}], url, headers={"Link": f'<{nxt}>; rel="next"'})

    client = _orgs_client(monkeypatch, endless)
    with pytest.raises(oauth_svc.OAuthError) as excinfo:
        await oauth_svc.fetch_org_logins(_github_policy_provider(), {}, "t")
    assert excinfo.value.code == "oauth_provider_invalid_response"
    assert len(client.calls) == 10


async def test_oauth_callback_signs_in_when_the_jwks_cannot_be_read(
    app_client, oauth_on, monkeypatch
):
    """An unreadable key set is reported by `_jwks` as an OAuthError, which
    `claims_from_id_token` answers with `None`, so the callback completes on the
    userinfo path. The narrowed handler is the only thing standing between a JWKS
    the IdP cannot serve and the 500 an unwrapped failure raises here, so the
    boundary is driven from the route rather than only from the service."""
    _mock_oauth(
        monkeypatch, sub="jwks-down", email="jwks-down@example.com", jwks_uri="file:///etc/passwd"
    )
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302, resp.text
    assert resp.headers["location"].startswith("http://localhost:5173/oauth/callback?code=")
    assert await _user_count() == before + 1


async def test_oauth_domain_restriction_refuses_generic_and_audits_no_leak(
    app_client, oauth_on, monkeypatch
):
    _set_provider_entry(monkeypatch, allowed_email_domains=["allowed-domain.example"])
    _mock_oauth(monkeypatch)
    bus = _swap_recording_bus(monkeypatch)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.status_code == 302
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert "allowed-domain.example" not in resp.headers["location"]
    assert "registration" not in resp.headers["location"]
    assert await _user_count() == before
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_rejected"
    assert audits[0]["details"]["provider"] == "testidp"
    assert audits[0]["details"]["reason"] == "domain"
    _assert_no_allowlist_leak(bus, "allowed-domain.example")


async def test_oauth_domain_restriction_charges_budget_exactly_once(
    app_client, oauth_on, monkeypatch
):
    # F1 probe for this branch's restriction exit: exactly one charge per
    # refusal (budget 2 -> 302, 302, 429). The parallel #1863 branch is not
    # in this tree; see the PR body for its fold site.
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 2)
    _set_provider_entry(monkeypatch, allowed_email_domains=["allowed-domain.example"])
    _mock_oauth(monkeypatch)

    async def attempt():
        _, resp = await _callback(app_client, monkeypatch)
        return resp

    await _assert_charged_exactly_once(attempt)


async def test_oauth_hd_restriction_audits_no_leak(app_client, oauth_on, monkeypatch):
    _set_provider_entry(monkeypatch, allowed_hd=["good-hd.example"])
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-hd", "email": "hd@example.com", "name": "Hd User"},
        claims={"sub": "sub-hd", "hd": "bad-hd.example"},
    )
    bus = _swap_recording_bus(monkeypatch)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert "good-hd.example" not in resp.headers["location"]
    assert await _user_count() == before
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_rejected"
    assert audits[0]["details"]["reason"] == "hd"
    _assert_no_allowlist_leak(bus, "good-hd.example", "bad-hd.example")


async def test_oauth_tid_restriction_audits_no_leak(app_client, oauth_on, monkeypatch):
    _set_provider_entry(monkeypatch, allowed_tids=["good-tid-123"])
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-tid", "email": "tid@example.com", "tid": "good-tid-123"},
        claims={"sub": "sub-tid", "tid": "other-tid"},
    )
    bus = _swap_recording_bus(monkeypatch)
    before = await _user_count()
    _, resp = await _callback(app_client, monkeypatch)
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert "good-tid-123" not in resp.headers["location"]
    assert await _user_count() == before
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_rejected"
    assert audits[0]["details"]["reason"] == "tid"
    _assert_no_allowlist_leak(bus, "good-tid-123", "other-tid")


async def test_oauth_hd_tid_restrictions_pass_and_refuse(app_client, oauth_on, monkeypatch):
    before = await _user_count()
    _set_provider_entry(monkeypatch, allowed_hd=["good-hd.example"])
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-hd1", "email": "hd1@example.com"},
        claims={"sub": "sub-hd1", "hd": "wrong.example"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="hd1")
    assert "sign-in%20failed" in resp.headers["location"]
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-hd1", "email": "hd1@example.com"},
        claims={"sub": "sub-hd1"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="hd2")
    assert "sign-in%20failed" in resp.headers["location"]
    assert await _user_count() == before
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-hd1", "email": "hd1@example.com"},
        claims={"sub": "sub-hd1", "hd": "GOOD-HD.example"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="hd3")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1
    _set_provider_entry(monkeypatch, allowed_tids=["good-tid"])
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-tid1", "email": "tid1@example.com", "tid": "good-tid"},
        claims={"sub": "sub-tid1"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="tid1")
    assert "sign-in%20failed" in resp.headers["location"]
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "sub-tid1", "email": "tid1@example.com"},
        claims={"sub": "sub-tid1", "tid": "good-tid"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="tid2")
    assert "/oauth/callback?code=" in resp.headers["location"]


async def test_oauth_returning_linked_user_outside_restriction_refused(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch)
    _, first = await _callback(app_client, monkeypatch, state="r1")
    assert "/oauth/callback?code=" in first.headers["location"]
    async with SessionFactory() as s:
        user_id = (await s.execute(select(User.id).where(User.email == SSO_EMAIL))).scalar_one()
    links_before = await _link_count("testidp", user_id)
    users_before = await _user_count()
    _set_provider_entry(monkeypatch, allowed_email_domains=["other.example"])
    _, resp = await _callback(app_client, monkeypatch, state="r2")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert await _user_count() == users_before
    assert await _link_count("testidp", user_id) == links_before
    _set_provider_entry(monkeypatch, allowed_email_domains=["example.com"])
    _, resp = await _callback(app_client, monkeypatch, state="r3")
    assert "/oauth/callback?code=" in resp.headers["location"]


async def test_oauth_github_org_restrictions(app_client, github_on, monkeypatch):
    gh = {
        **GITHUB,
        "orgs_url": "https://api.github.com/user/orgs",
        "allowed_github_orgs": ["acme"],
        "scopes": "read:user user:email read:org",
    }
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([gh]))
    user = {"id": 4242, "login": "octocat", "email": "octo@example.com"}
    before = await _user_count()
    calls = _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
        org_pages=[([{"login": "other-org"}], {})],
    )
    _, resp = await _callback(app_client, monkeypatch, state="org1", provider="github")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert "https://api.github.com/user/orgs" in calls
    assert await _user_count() == before
    calls = _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
        org_pages=[
            (
                [{"login": "other-org"}],
                {"Link": '<https://api.github.com/user/orgs?page=2>; rel="next"'},
            ),
            ([{"login": "AcMe"}], {}),
        ],
    )
    _, resp = await _callback(app_client, monkeypatch, state="org2", provider="github")
    assert "/oauth/callback?code=" in resp.headers["location"], resp.headers.get("location")
    assert await _user_count() == before + 1
    assert "https://api.github.com/user/orgs?page=2" in calls
    calls = _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
        org_pages=[([{"login": "acme"}], {})],
        orgs_status=403,
    )
    _, resp = await _callback(app_client, monkeypatch, state="org3", provider="github")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    monkeypatch.setattr(
        settings,
        "oauth_providers",
        json.dumps([{**gh, "allowed_email_domains": ["nope.example"]}]),
    )
    calls = _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "octo@example.com", "primary": True, "verified": True}],
    )
    _, resp = await _callback(app_client, monkeypatch, state="org4", provider="github")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert not [c for c in calls if "/orgs" in c]


async def test_oauth_org_rejection_and_fetch_failure_audits_no_leak(
    app_client, github_on, monkeypatch
):
    gh = {
        **GITHUB,
        "orgs_url": "https://api.github.com/user/orgs",
        "allowed_github_orgs": ["acme-org"],
        "scopes": "read:user user:email read:org",
    }
    monkeypatch.setattr(settings, "oauth_providers", json.dumps([gh]))
    user = {"id": 777, "login": "octocat", "email": "org-audit@example.com"}
    bus = _swap_recording_bus(monkeypatch)
    _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "org-audit@example.com", "primary": True, "verified": True}],
        org_pages=[([{"login": "other-org"}], {})],
    )
    _, resp = await _callback(app_client, monkeypatch, state="oa1", provider="github")
    assert "sign-in%20failed" in resp.headers["location"]
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_rejected"
    assert audits[0]["details"]["reason"] == "org"
    assert audits[0]["details"]["provider"] == "github"
    _assert_no_allowlist_leak(bus, "acme-org", "other-org")
    _fake_httpx(
        monkeypatch,
        user=user,
        emails=[{"email": "org-audit@example.com", "primary": True, "verified": True}],
        org_pages=[([{"login": "acme-org"}], {})],
        orgs_status=403,
    )
    _, resp = await _callback(app_client, monkeypatch, state="oa2", provider="github")
    assert "sign-in%20failed" in resp.headers["location"]
    audits = _rejection_audits(bus)
    assert len(audits) == 2
    assert audits[1]["action"] == "user.oauth_sign_in_failed"
    assert audits[1]["details"]["reason"] == "failure"
    _assert_no_allowlist_leak(bus, "acme-org")


async def test_oauth_allow_signup_matrix(app_client, oauth_on, monkeypatch):
    before = await _user_count()
    _set_provider_entry(monkeypatch, allow_signup=False)
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    _mock_oauth(monkeypatch, sub="su-off", email="su-off@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="su1")
    assert "registration" in resp.headers["location"]
    assert "allow_signup" not in resp.headers["location"]
    assert await _user_count() == before
    _set_provider_entry(monkeypatch, allow_signup=True)
    monkeypatch.setattr(settings, "auth_allow_registration", False)
    _mock_oauth(monkeypatch, sub="su-on", email="su-on@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="su2")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1
    _set_provider_entry(monkeypatch)
    _mock_oauth(monkeypatch, sub="su-absent", email="su-absent@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="su3")
    assert "registration" in resp.headers["location"]
    assert await _user_count() == before + 1
    _set_provider_entry(monkeypatch, allow_signup=False)
    monkeypatch.setattr(settings, "auth_allow_registration", True)
    _mock_oauth(monkeypatch, sub="su-on", email="su-on@example.com")
    _, resp = await _callback(app_client, monkeypatch, state="su4")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _user_count() == before + 1


async def test_oauth_signup_refusal_audits_no_leak(app_client, oauth_on, monkeypatch):
    _set_provider_entry(monkeypatch, allow_signup=False)
    _mock_oauth(monkeypatch, sub="su-audit", email="su-audit@example.com")
    bus = _swap_recording_bus(monkeypatch)
    _, resp = await _callback(app_client, monkeypatch)
    assert "registration" in resp.headers["location"]
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_rejected"
    assert audits[0]["details"]["reason"] == "signup"
    assert audits[0]["details"]["provider"] == "testidp"
    assert "allow_signup" not in json.dumps(audits[0]["details"])
    _assert_no_allowlist_leak(bus, "su-audit@example.com@allowed")


async def test_oauth_entra_email_fallback_route(app_client, oauth_on, monkeypatch):
    before = await _user_count()
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "entra-1"},
        claims={"sub": "entra-1", "preferred_username": "User@Contoso.com", "tid": "tenant-1"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="en1")
    assert "/oauth/callback?code=" in resp.headers["location"], resp.headers.get("location")
    assert await _account_email(app_client, resp) == "user@contoso.com"
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "entra-2"},
        claims={"sub": "entra-2", "upn": "Second@Contoso.com"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="en2")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert await _account_email(app_client, resp) == "second@contoso.com"
    assert await _user_count() == before + 2
    _mock_oauth(
        monkeypatch,
        userinfo={"sub": "entra-3"},
        claims={"sub": "entra-3", "preferred_username": "no-at-sign"},
    )
    _, resp = await _callback(app_client, monkeypatch, state="en3")
    assert resp.headers["location"] == "http://localhost:5173/login?error=sign-in%20failed"
    assert await _user_count() == before + 2


async def test_oauth_audit_success_bad_state_and_upstream_failure(
    app_client, oauth_on, monkeypatch
):
    _mock_oauth(monkeypatch)
    bus = _swap_recording_bus(monkeypatch)
    _, resp = await _callback(app_client, monkeypatch, state="au1")
    assert "/oauth/callback?code=" in resp.headers["location"]
    assert _rejection_audits(bus) == []
    resp = await _bogus_callback(app_client)
    assert resp.status_code == 302
    assert _rejection_audits(bus) == []
    import src.api.routes.oauth as oauth_routes

    async def boom(provider, doc, *, code, redirect_uri, code_verifier):
        raise oauth_svc.OAuthError("upstream down")

    monkeypatch.setattr(oauth_routes, "exchange_code", boom)
    _, resp = await _callback(app_client, monkeypatch, state="au2")
    assert "sign-in%20failed" in resp.headers["location"]
    audits = _rejection_audits(bus)
    assert len(audits) == 1
    assert audits[0]["action"] == "user.oauth_sign_in_failed"
    assert audits[0]["details"]["reason"] == "failure"
    assert audits[0]["details"]["provider"] == "testidp"
