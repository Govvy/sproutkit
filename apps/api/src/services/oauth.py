"""Generic OIDC/OAuth2 login over stdlib + httpx + PyJWT (no new dependency).

One config shape covers every enterprise IdP: OIDC discovery
(discovery_url or issuer) for Google/Microsoft Entra/Okta/GitLab, or
explicit authorize/token/userinfo URLs for non-OIDC providers like GitHub.
The authorization-code flow uses PKCE (S256) on every provider; the verifier
lives in the server-side state entry, never in the browser. Unconditional on
purpose: RFC 6749 §3.1 obliges a compliant authorization server to ignore
unknown authorize params, so a per-provider toggle only helps an AS that
rejects them. Secrets come from env
(OAUTH_PROVIDERS JSON); only ids and display names ever leave the server.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt

from src.core.cache import SingleFlight, TtlCache
from src.core.errors import CodedError
from src.settings import settings

logger = logging.getLogger(__name__)

STATE_TTL_HINT = "oauth:state:"
CODE_TTL_HINT = "oauth:code:"
LINK_TTL_HINT = "oauth:link:"

DEFAULT_SCOPES = "openid email profile"

# A plain-http IdP on loopback cannot offer https, and loopback is not routable
# off the machine, so it is the one scheme exception the origin guards allow.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Providers serialise the boolean flags on an email entry as a real JSON
# boolean, as a string, or as a number, so they are read against an allowlist:
# anything else is refused rather than read by truthiness, where "false" and
# "no" would both read as verified.
_AFFIRMATIVE_FLAGS = frozenset({"true", "1", "yes"})


def _affirmative(value: Any) -> bool:
    return str(value).strip().lower() in _AFFIRMATIVE_FLAGS


def _clean_email(value: Any) -> str:
    """A provider-supplied address, stripped; empty unless it is a string.

    A non-string is refused rather than coerced, so a list address cannot
    become the account email as "['a@b.c']".
    """
    return value.strip() if isinstance(value, str) else ""


# One shared in-flight fetch per cache key, so a burst of callers that miss the
# cache (or bypass it for a refresh) costs the IdP one request, not one per caller.
_inflight = SingleFlight()


class OAuthError(CodedError):
    code = "oauth_error"


@dataclass
class ProviderConfig:
    id: str
    display_name: str
    client_id: str
    client_secret: str
    scopes: str = DEFAULT_SCOPES
    discovery_url: str | None = None
    issuer: str | None = None
    authorize_url: str | None = None
    token_url: str | None = None
    userinfo_url: str | None = None
    emails_url: str | None = None
    jwks_uri: str | None = None
    allowed_email_domains: tuple[str, ...] = ()
    allowed_hd: tuple[str, ...] = ()
    allowed_tids: tuple[str, ...] = ()
    allowed_github_orgs: tuple[str, ...] = ()
    orgs_url: str | None = None
    allow_signup: bool | None = None

    @property
    def label(self) -> str:
        return self.display_name or self.id


def _provider_from(raw: dict[str, Any], provider_id: str) -> ProviderConfig:
    """One OAUTH_PROVIDERS entry as a config object, every URL field a str."""
    return ProviderConfig(
        id=provider_id,
        display_name=str(raw.get("display_name") or provider_id),
        client_id=str(raw.get("client_id") or ""),
        client_secret=str(raw.get("client_secret") or ""),
        scopes=str(raw.get("scopes") or DEFAULT_SCOPES),
        discovery_url=str(raw.get("discovery_url") or "") or None,
        issuer=str(raw.get("issuer") or "") or None,
        authorize_url=str(raw.get("authorize_url") or "") or None,
        token_url=str(raw.get("token_url") or "") or None,
        userinfo_url=str(raw.get("userinfo_url") or "") or None,
        emails_url=str(raw.get("emails_url") or "").strip() or None,
        orgs_url=str(raw.get("orgs_url") or "").strip() or None,
        jwks_uri=str(raw.get("jwks_uri") or "") or None,
    )


def _apply_policy_keys(
    raw: dict[str, Any], provider: ProviderConfig, provider_id: str, index: int
) -> str | None:
    """Parse the per-provider policy keys onto `provider`; rejection or None.

    Only called from `validated_oauth_providers`, never from
    `untrusted_emails_urls`, so a wrongly shaped value rejects the entry
    instead of crashing boot. Rejections name the key only, never a value.
    Normalization: strip and lowercase; domain and hd entries also drop a
    leading `@`, domain entries a trailing `.`; duplicates keep first order.
    """
    prefix = f"oauth provider '{provider_id}' (entry {index}) rejected: "
    normalized: dict[str, tuple[str, ...]] = {}
    for key in (
        "allowed_email_domains",
        "allowed_hd",
        "allowed_tids",
        "allowed_github_orgs",
    ):
        if key not in raw:
            normalized[key] = ()
            continue
        value = raw[key]
        if not isinstance(value, list) or any(
            not isinstance(item, str) or not item.strip() for item in value
        ):
            return f"{prefix}{key} must be a list of strings"
        entries: list[str] = []
        for item in value:
            cleaned = item.strip().lower()
            if key in ("allowed_email_domains", "allowed_hd"):
                cleaned = cleaned.removeprefix("@")
            if key == "allowed_email_domains":
                cleaned = cleaned.rstrip(".")
            if cleaned and cleaned not in entries:
                entries.append(cleaned)
        if value and not entries:
            return f"{prefix}{key} entries normalize to empty"
        normalized[key] = tuple(entries)
    if "allow_signup" in raw and type(raw["allow_signup"]) is not bool:
        return f"{prefix}allow_signup must be a boolean"
    if normalized["allowed_github_orgs"] and not provider.orgs_url:
        return f"{prefix}allowed_github_orgs requires orgs_url"
    if provider.orgs_url and not _origin_ok(provider.orgs_url):
        return f"{prefix}orgs_url must be https on an allowed origin"
    provider.allowed_email_domains = normalized["allowed_email_domains"]
    provider.allowed_hd = normalized["allowed_hd"]
    provider.allowed_tids = normalized["allowed_tids"]
    provider.allowed_github_orgs = normalized["allowed_github_orgs"]
    provider.allow_signup = raw.get("allow_signup") if "allow_signup" in raw else None
    return None


def validated_oauth_providers() -> tuple[list[ProviderConfig], list[str]]:
    """Valid providers plus one secret-free rejection reason per bad entry.

    Parses the raw ``settings.oauth_providers`` string, not the lossy
    ``oauth_provider_list`` property, so blank config (valid, no providers)
    stays distinguishable from malformed or non-list JSON (one rejection).
    Rejection strings name an entry by index and usable id only; they never
    carry the raw config text or any other field value.
    """
    raw_text = settings.oauth_providers or ""
    if not raw_text.strip():
        return [], []
    try:
        parsed = json.loads(raw_text)
    except ValueError:
        return [], ["OAUTH_PROVIDERS is not valid JSON"]
    if not isinstance(parsed, list):
        return [], ["OAUTH_PROVIDERS is not a list"]

    valid: list[ProviderConfig] = []
    rejections: list[str] = []
    seen: set[str] = set()
    for index, raw in enumerate(parsed):
        if not isinstance(raw, dict):
            rejections.append(f"oauth provider entry {index} rejected: not an object")
            continue
        raw_id = raw.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            rejections.append(f"oauth provider entry {index} rejected: missing or invalid id")
            continue
        provider_id = raw_id.strip()
        provider = _provider_from(raw, provider_id)
        # Strip-check, i.e. whitespace-only counts as missing, and store the
        # stripped values so login never sends a whitespace credential/URL.
        provider.display_name = provider.display_name.strip()
        provider.client_id = provider.client_id.strip()
        provider.client_secret = provider.client_secret.strip()
        provider.scopes = provider.scopes.strip() or DEFAULT_SCOPES
        for field in (
            "discovery_url",
            "issuer",
            "authorize_url",
            "token_url",
            "userinfo_url",
            "emails_url",
            "orgs_url",
            "jwks_uri",
        ):
            value = getattr(provider, field)
            setattr(provider, field, value.strip() or None if value else None)
        if not provider.client_id or not provider.client_secret:
            rejections.append(
                f"oauth provider '{provider_id}' (entry {index}) rejected: "
                "missing client credentials"
            )
            continue
        if not (
            provider.discovery_url
            or provider.issuer
            or (provider.authorize_url and provider.token_url)
        ):
            rejections.append(
                f"oauth provider '{provider_id}' (entry {index}) rejected: "
                "no usable endpoints (need discovery_url or issuer, "
                "or both authorize_url and token_url)"
            )
            continue
        rejection = _apply_policy_keys(raw, provider, provider_id, index)
        if rejection is not None:
            rejections.append(rejection)
            continue
        if provider_id in seen:
            rejections.append(
                f"oauth provider '{provider_id}' (entry {index}) rejected: duplicate id"
            )
            continue
        seen.add(provider_id)
        valid.append(provider)
    return valid, rejections


def get_provider(provider_id: str) -> ProviderConfig:
    valid, _rejections = validated_oauth_providers()
    for provider in valid:
        if provider.id == provider_id:
            return provider
    raise OAuthError(f"unknown oauth provider '{provider_id}'", code="oauth_provider_unknown")


def untrusted_emails_urls() -> list[str]:
    """Provider ids whose emails_url the origin guard would refuse.

    Called at boot so a config that cannot sign in is reported at deploy time
    rather than at the first callback. The check is config-only - no discovery
    document is fetched here - so a provider whose emails_url is anchored only
    by the document is reported even though the callback accepts it.
    """
    untrusted: list[str] = []
    for raw in settings.oauth_provider_list:
        # An entry that is not a dict, or whose id is not a string, can never be
        # selected by get_provider(), so it is not a provider to report on either.
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            continue
        provider = _provider_from(raw, raw["id"])
        if provider.emails_url and not _endpoint_trusted(provider, {}, provider.emails_url):
            untrusted.append(provider.id)
    return untrusted


async def _discovery(provider: ProviderConfig, cache: TtlCache) -> dict[str, Any]:
    """OIDC discovery document, cached; explicit URLs skip discovery entirely."""
    if provider.discovery_url is None and provider.issuer is None:
        return {
            "authorization_endpoint": provider.authorize_url,
            "token_endpoint": provider.token_url,
            "userinfo_endpoint": provider.userinfo_url,
            "jwks_uri": provider.jwks_uri,
        }
    url = (
        provider.discovery_url or f"{provider.issuer.rstrip('/')}/.well-known/openid-configuration"
    )
    # The document names every endpoint a secret is later sent to, so it is
    # fetched over https only: a plaintext one is an on-path attacker's to write.
    if not _origin_ok(url):
        raise OAuthError(
            f"discovery_url for '{provider.id}' must be https", code="oauth_provider_misconfigured"
        )
    key = f"oauth:discovery:{provider.id}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    async def fetch() -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                doc = resp.json()
        except Exception as exc:
            raise OAuthError(
                f"could not load discovery document for '{provider.id}': {_failure_detail(exc)}",
                code="oauth_provider_unreachable",
            ) from exc
        if not isinstance(doc, dict):
            raise OAuthError(
                f"discovery document for '{provider.id}' is not an object",
                code="oauth_provider_invalid_response",
            )
        cache.set(key, doc)
        return doc

    return await _inflight.run(key, fetch)


def _pkce_pair() -> tuple[str, str]:
    """RFC 7636 verifier + its S256 challenge; token_urlsafe(64) is 86
    unreserved characters, inside the 43..128 the RFC allows."""
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


def build_authorize_url(
    provider: ProviderConfig,
    doc: dict[str, Any],
    cache: TtlCache,
    redirect_uri: str,
    *,
    link_user_id: str | None = None,
) -> tuple[str, str]:
    endpoint = doc.get("authorization_endpoint") or provider.authorize_url
    if not endpoint:
        raise OAuthError(
            f"oauth provider '{provider.id}' has no authorize endpoint",
            code="oauth_provider_misconfigured",
        )
    state = secrets.token_urlsafe(32)
    verifier, challenge = _pkce_pair()
    nonce = secrets.token_urlsafe(32)
    browser_token = secrets.token_urlsafe(32)
    saved: dict[str, Any] = {
        "provider": provider.id,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "nonce": nonce,
        "browser_token": browser_token,
    }
    if link_user_id is not None:
        saved["link_user_id"] = link_user_id
    cache.set(STATE_TTL_HINT + state, saved)
    params = httpx.QueryParams(
        {
            "response_type": "code",
            "client_id": provider.client_id,
            "redirect_uri": redirect_uri,
            "scope": provider.scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "nonce": nonce,
        }
    )
    return f"{endpoint}?{params}", browser_token


def consume_state(cache: TtlCache, state: str) -> dict[str, Any]:
    entry = cache.get(STATE_TTL_HINT + state)
    if entry is None:
        raise OAuthError("invalid or expired state", code="oauth_state_invalid")
    # Single-use: drop so a replayed callback cannot mint another code.
    cache.delete(STATE_TTL_HINT + state)
    if (
        not isinstance(entry, dict)
        or not entry.get("provider")
        or not entry.get("code_verifier")
        or not entry.get("nonce")
        or not entry.get("browser_token")
    ):
        raise OAuthError("invalid or expired state", code="oauth_state_invalid")
    return entry


def _browser_secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def mint_link_token(cache: TtlCache, user_id: str) -> tuple[str, str]:
    """Short-lived, single-use ticket meaning 'attach the next identity to
    this user'. Minted only for an already-authenticated caller, so it is a
    convenience, not an authorization grant on its own.

    Also returns an independent browser secret for the minting browser to
    present at authorize time (#2037); only its SHA-256 digest is stored."""
    token = secrets.token_urlsafe(32)
    browser_secret = secrets.token_urlsafe(32)
    cache.set(
        LINK_TTL_HINT + token,
        {"user_id": user_id, "browser_secret_hash": _browser_secret_hash(browser_secret)},
    )
    return token, browser_secret


def consume_link_token(cache: TtlCache, token: str, supplied_browser_secret: str | None) -> str:
    entry = cache.get(LINK_TTL_HINT + token)
    if entry is None:
        raise OAuthError("invalid or expired link token", code="oauth_link_token_invalid")
    # Browser proof is checked before consuming: a missing/mismatching proof
    # (or a pre-binding entry without a stored hash) fails generically and
    # leaves the token usable from the minting browser until expiry.
    stored_hash = entry.get("browser_secret_hash") if isinstance(entry, dict) else None
    if (
        not supplied_browser_secret
        or not isinstance(stored_hash, str)
        or not stored_hash
        or not secrets.compare_digest(_browser_secret_hash(supplied_browser_secret), stored_hash)
    ):
        raise OAuthError("invalid or expired link token", code="oauth_link_token_invalid")
    # Single-use: drop before validating, mirroring consume_state.
    cache.delete(LINK_TTL_HINT + token)
    if not isinstance(entry, dict) or not entry.get("user_id"):
        raise OAuthError("invalid or expired link token", code="oauth_link_token_invalid")
    return str(entry["user_id"])


async def exchange_code(
    provider: ProviderConfig,
    doc: dict[str, Any],
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str,
) -> dict[str, Any]:
    endpoint = doc.get("token_endpoint") or provider.token_url
    if not endpoint:
        raise OAuthError(
            f"oauth provider '{provider.id}' has no token endpoint",
            code="oauth_provider_misconfigured",
        )
    # client_secret is posted here, so the token endpoint gets the same origin
    # check as the bearer-bearing ones, before the client is built.
    if not _endpoint_trusted(provider, doc, endpoint):
        raise OAuthError(
            f"token endpoint for '{provider.id}' is not https on a host the provider names",
            code="oauth_provider_misconfigured",
        )

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": provider.client_id,
                    "client_secret": provider.client_secret,
                    "code_verifier": code_verifier,
                },
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            tokens = resp.json()
    except Exception as exc:
        # The body names the cause the status cannot ("invalid_grant" vs. a
        # rejected code_verifier); log-only, the redirect detail stays
        # allowlisted. CR and LF are flattened so a provider cannot forge lines.
        body = getattr(getattr(exc, "response", None), "text", "")
        if body:
            logger.warning(
                "oauth token endpoint error body provider=%s: %s",
                provider.id,
                _single_line(body),
            )
        raise OAuthError(
            f"code exchange failed: {_failure_detail(exc)}", code="oauth_code_exchange_failed"
        ) from exc
    # The callback reads id_token and access_token off the result and catches
    # only OAuthError, so a list, string or null body has to fail here: its
    # AttributeError would escape as a 500.
    if not isinstance(tokens, dict):
        raise OAuthError(
            f"token response for '{provider.id}' is not an object",
            code="oauth_provider_invalid_response",
        )
    return tokens


async def _jwks(
    provider: ProviderConfig, doc: dict[str, Any], cache: TtlCache, refresh: bool = False
) -> dict[str, Any]:
    """The provider's key set, cached next to discovery so a login does not refetch it.

    Fetched over httpx rather than `jwt.PyJWKClient` so the round trip is awaited
    (PyJWKClient fetches with blocking urllib) and covered by the same 10s timeout
    as the module's other IdP calls.

    `refresh=True` skips only the cache read, so a kid the provider does not
    publish still costs one extra IdP round trip per login that meets it.
    Concurrent misses share a single in-flight fetch; a sequential miss after a
    completed fetch pays its own request, because a failed or unusable set is
    never cached (#1024). Bounding the sequential case needs a fetch timestamp
    on the cached document; the cost is kept because the path requires a
    completed code exchange.
    """
    uri = doc.get("jwks_uri") or provider.jwks_uri
    # The non-string case is refused here rather than left to httpx, whose TypeError
    # does not say which provider published it.
    if not isinstance(uri, str) or not uri:
        raise OAuthError(
            f"oauth provider '{provider.id}' has no usable jwks_uri",
            code="oauth_provider_misconfigured",
        )
    key = f"oauth:jwks:{provider.id}"
    cached = None if refresh else cache.get(key)
    if cached is not None:
        return cached

    async def fetch() -> dict[str, Any]:
        try:
            # `PyJWKClient` fetched through urllib, which follows redirects; httpx does not
            # follow them by default.
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(uri)
                resp.raise_for_status()
                keys = resp.json()
            # Parsed and checked before it is cached: a body that is not an object, or a
            # set with no key a token could verify against, would otherwise sit in the
            # cache for its whole TTL and cost a refetch on every login that meets it.
            # Both gates raise OAuthError, which the re-raise below passes through with
            # its reason intact; anything else raised here is flattened by
            # `_failure_detail` to "HTTP <status>" or a bare type name, which is why
            # `_signing_candidates` has to stay inside the try.
            if not isinstance(keys, dict):
                raise OAuthError(
                    f"key set for '{provider.id}' is not an object",
                    code="oauth_provider_invalid_response",
                )
            if not _signing_candidates(keys):
                raise OAuthError(
                    f"no key published for signing by '{provider.id}'",
                    code="oauth_provider_invalid_response",
                )
        except OAuthError:
            raise
        except Exception as exc:
            raise OAuthError(
                f"could not load signing keys: {_failure_detail(exc)}",
                code="oauth_provider_unreachable",
            ) from exc
        cache.set(key, keys)
        return keys

    return await _inflight.run(key, fetch)


def _norm_issuer(issuer: str | None) -> str | None:
    """Trailing slash normalized away, so a cosmetic slash decides nothing.

    A non-string -- the token's `iss` is signed input, and a `ProviderConfig` can
    be built by hand -- normalizes to None, which fails the pin closed rather
    than raising.
    """
    return issuer.rstrip("/") if isinstance(issuer, str) and issuer else None


def _signing_candidates(jwks_doc: dict[str, Any]) -> list[jwt.PyJWK]:
    """The published keys a token could be verified against.

    Mirrors `jwt.PyJWKClient.get_signing_key`: only keys published for signing that
    carry a kid are candidates.
    """
    return [
        k
        for k in jwt.PyJWKSet.from_dict(jwks_doc).keys
        if k.public_key_use in (None, "sig") and k.key_id
    ]


def _signing_key(jwks_doc: dict[str, Any], id_token: str) -> jwt.PyJWK | None:
    """The signing key whose kid the token names, or None when the set has no match.

    A token without a kid is refused rather than verified against the sole published key.
    """
    kid = jwt.get_unverified_header(id_token).get("kid")
    return next((k for k in _signing_candidates(jwks_doc) if k.key_id == kid), None)


async def claims_from_id_token(
    provider: ProviderConfig,
    doc: dict[str, Any],
    id_token: str,
    cache: TtlCache,
    *,
    expected_nonce: str | None = None,
) -> dict[str, Any] | None:
    """Verify the id_token signature via JWKS; None when unverifiable."""
    # The operator's configured issuer is the pin; the discovery document only
    # fills in a provider that names none, and one naming a different issuer is
    # refused. That is a consistency check, not a standalone pin: the document
    # still names the verifying keys via `jwks_uri`, so a document under
    # hostile control still controls the keys. A disagreement is a hard login
    # failure, not a fallback. Entra `common`/`organizations` multi-tenant
    # endpoints are deliberately not supported: their tokens' `iss` varies
    # per tenant, so the exact pin would become a pattern and could admit
    # personal accounts. Configure one entry per tenant with that tenant's
    # issuer pinned instead; `allowed_tids` adds defence in depth.
    doc_issuer = doc.get("issuer")
    if doc_issuer is not None and not isinstance(doc_issuer, str):
        # Malformed input, not a disagreement: log it as such, so a triage of a
        # suspected takeover is not sent after a compromise that did not happen.
        logger.warning("unreadable issuer in discovery document for provider %s", provider.id)
        return None
    if provider.issuer and doc_issuer and _norm_issuer(provider.issuer) != _norm_issuer(doc_issuer):
        logger.warning("discovery issuer mismatch for provider %s", provider.id)
        return None
    issuer = _norm_issuer(provider.issuer or doc_issuer)
    if not issuer:
        # Nothing to compare `iss` against, so only its presence is enforced.
        logger.warning("no issuer configured for provider %s; id_token iss not pinned", provider.id)
    try:
        try:
            jwks_doc = await _jwks(provider, doc, cache)
        except Exception as exc:
            # Only a fetch failure is an outage. An unknown kid and an unparseable
            # token raise below and keep the generic line, so an outage that
            # reads as an attack is the ambiguity this split exists to remove.
            logger.warning(
                "jwks fetch failed for provider %s: %s",
                provider.id,
                _single_line(exc),
                exc_info=logger.isEnabledFor(logging.DEBUG),
            )
            return None
        key = _signing_key(jwks_doc, id_token)
        if key is None:
            # A kid the cached set has never seen is the one case a refetch can fix.
            try:
                jwks_doc = await _jwks(provider, doc, cache, refresh=True)
            except Exception as exc:
                logger.warning(
                    "jwks fetch failed for provider %s: %s",
                    provider.id,
                    _single_line(exc),
                    exc_info=logger.isEnabledFor(logging.DEBUG),
                )
                return None
            key = _signing_key(jwks_doc, id_token)
        if key is None:
            raise OAuthError("no matching signing key", code="oauth_signing_key_missing")
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256", "ES256"],
            audience=provider.client_id,
            # `iss` is checked below instead of by PyJWT: it matches byte for
            # byte, and a slash-terminated issuer is a legal OIDC shape
            # (Discovery 1.0 §3), so the token's value needs the same
            # normalization the expected one already gets.
            options={"require": ["exp", "iss", "sub"], "verify_iss": False},
        )
        if issuer and _norm_issuer(claims["iss"]) != issuer:
            raise jwt.InvalidIssuerError("Issuer does not match")
        if expected_nonce is not None and claims.get("nonce") != expected_nonce:
            logger.warning("id_token nonce mismatch for provider %s", provider.id)
            return None
        return claims

    except (OAuthError, jwt.PyJWTError) as exc:
        # Only these two are verification failures, so only these two mean "no
        # claims". OAuthError is `_jwks` reporting the IdP side — unreachable, an
        # HTTP error, a body that is not a usable key set, a non-JSON or non-UTF-8
        # body, a response cut off mid-body — and the "no matching signing key"
        # below. PyJWTError is `jwt.decode` refusing the token: expired, wrong
        # audience or issuer, or signed by another key. Anything else is a defect
        # in this module or in the provider config and has to reach the traceback
        # instead of being reported as a rejected login.

        # The message can echo token-supplied header data (an unknown `crit`
        # extension echoes its name), so it is flattened like the body above.
        logger.warning(
            "id_token verification failed for provider %s: %s: %s",
            provider.id,
            type(exc).__name__,
            _single_line(exc),
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
        return None


async def _verified_email_entries(
    client: httpx.AsyncClient, url: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    """Affirmative-verified entries from a provider's email list, in list order."""
    resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()
    return (
        [
            e
            for e in data
            if isinstance(e, dict)
            and _affirmative(e.get("verified"))
            and _clean_email(e.get("email"))
        ]
        if isinstance(data, list)
        else []
    )


async def _verified_email(client: httpx.AsyncClient, url: str, headers: dict[str, str]) -> str:
    """Primary verified address from a provider's email list.

    GitHub returns a null email from /user whenever the account keeps its
    address private, and only this endpoint states whether an address is
    verified. The claim is the provider's, not proof of mailbox control, so an
    entry is taken only when its `verified` flag reads as affirmative and its
    address is present once stripped. Both flags go through the same allowlist,
    so "false" is not a claim of verification on either.
    """
    entries = await _verified_email_entries(client, url, headers)
    # No primary flag: fall back to the provider's list order, so the winner
    # is deterministic only while that ordering is stable.
    chosen = next((e for e in entries if _affirmative(e.get("primary"))), None) or next(
        iter(entries), None
    )
    return _clean_email(chosen.get("email")) if chosen else ""


async def _selected_email_verified(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], email: str
) -> bool:
    """Whether the selected address matches an affirmative-verified list entry."""
    target = _clean_email(email).lower()
    if not target:
        return False
    entries = await _verified_email_entries(client, url, headers)
    return any(_clean_email(e.get("email")).lower() == target for e in entries)


def _url_host_scheme(url: Any) -> tuple[str, str]:
    """Lower-cased (hostname, scheme) of a URL, or ("", "") when unusable."""
    if not isinstance(url, str) or not url:
        return "", ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "", ""
    return (parts.hostname or "").lower(), parts.scheme.lower()


def _origin_ok(url: Any) -> bool:
    """https, except plain http on loopback: a local IdP cannot offer https and
    loopback is not routable off the machine."""
    host, scheme = _url_host_scheme(url)
    return bool(host) and (scheme == "https" or (scheme == "http" and host in _LOOPBACK_HOSTS))


def _anchor_hosts(provider: ProviderConfig, doc: dict[str, Any]) -> set[str]:
    """Hosts named by the provider config, plus the ones in `doc`.

    authorize_url and the document's authorization_endpoint are excluded on
    purpose: they carry no secret, and an attacker-chosen authorize host would
    make itself the anchor.
    """
    anchors = (
        provider.issuer,
        provider.discovery_url,
        provider.token_url,
        provider.userinfo_url,
        provider.jwks_uri,
        doc.get("token_endpoint"),
        doc.get("userinfo_endpoint"),
        doc.get("jwks_uri"),
    )
    return {_url_host_scheme(a)[0] for a in anchors} - {""}


def _endpoint_trusted(provider: ProviderConfig, doc: dict[str, Any], url: Any) -> bool:
    """Whether a secret-bearing request may go to `url`.

    One rule for every destination (userinfo, token, emails): https on a host
    the operator's config or its discovery document names. The document counts
    because `_discovery` accepts it over https only, so it is as trustworthy as
    the config it came from - which is what lets a cross-host IdP pass (Google
    serves userinfo from openidconnect.googleapis.com, Entra from
    graph.microsoft.com) and what a forged document would have to defeat.
    """
    return _origin_ok(url) and _url_host_scheme(url)[0] in _anchor_hosts(provider, doc)


_CC_CONTROLS = "".join(map(chr, [*range(0x20), *range(0x7F, 0xA0)]))
_CC_TO_SPACE = str.maketrans(_CC_CONTROLS, " " * len(_CC_CONTROLS))


def _single_line(text: object, limit: int = 200) -> str:
    """Flatten every Cc control char to a space, then truncate: no log forging, no ANSI escapes."""
    return str(text).translate(_CC_TO_SPACE)[:limit]


def _failure_detail(exc: Exception) -> str:
    """HTTP status when the provider answered, else the exception type."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return f"HTTP {status}" if status else type(exc).__name__


async def fetch_userinfo(
    provider: ProviderConfig, doc: dict[str, Any], access_token: str
) -> dict[str, Any]:
    endpoint = doc.get("userinfo_endpoint") or provider.userinfo_url
    if not endpoint:
        return {}
    # Both bearer destinations are checked before the client is built: a refusal
    # raises its own OAuthError instead of being re-wrapped by the narrowed try
    # below, and the access token never leaves the process.
    if not _endpoint_trusted(provider, doc, endpoint):
        raise OAuthError(
            f"userinfo endpoint for '{provider.id}' is not https on a host the provider names",
            code="oauth_provider_misconfigured",
        )
    if provider.emails_url and not _endpoint_trusted(provider, doc, provider.emails_url):
        raise OAuthError(
            f"emails_url for '{provider.id}' is not https on a host the provider names",
            code="oauth_provider_misconfigured",
        )
    async with httpx.AsyncClient(timeout=10.0) as client:
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            resp = await client.get(endpoint, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise OAuthError(
                f"could not fetch user info for '{provider.id}' from {endpoint}: "
                f"{_failure_detail(exc)}",
                code="oauth_provider_unreachable",
            ) from exc
        if not isinstance(data, dict):
            return {}
        if provider.emails_url:
            try:
                selected = _clean_email(data.get("email"))
                if selected:
                    # Selection is unchanged: the profile address wins. The
                    # list is consulted only for its verified signal, and as
                    # the configured source it owns that signal.
                    data["email_verified"] = await _selected_email_verified(
                        client, provider.emails_url, headers, selected
                    )
                else:
                    data["email"] = await _verified_email(client, provider.emails_url, headers)
                    data["email_verified"] = bool(data["email"])
            except Exception as exc:
                # Branch on the status itself: the rendered detail is wording,
                # and rewording it must not silence the hint below.
                status = getattr(getattr(exc, "response", None), "status_code", None)
                detail = _failure_detail(exc)
                # GitHub answers 404 on /user/emails when the token lacks the
                # email scope: a config fix, so name the scopes to compare.
                if status == 404:
                    detail = (
                        f"HTTP 404, token likely lacks an email scope (asked: {provider.scopes})"
                    )
                raise OAuthError(
                    f"could not fetch verified email for '{provider.id}' from "
                    f"{provider.emails_url}: {detail}",
                    code="oauth_provider_unreachable",
                ) from exc
        return data


_MAX_ORG_PAGES = 10

_LINK_NEXT_RE = re.compile(r"<([^>]+)>\s*;\s*rel=\"?next\"?")


def _next_link(headers: Any) -> str | None:
    """The `rel="next"` URL from a Link header, or None."""
    if not headers:
        return None
    try:
        value = headers.get("Link") or headers.get("link") or ""
    except AttributeError:
        return None
    match = _LINK_NEXT_RE.search(value)
    return match.group(1).strip() or None if match else None


async def fetch_org_logins(
    provider: ProviderConfig, doc: dict[str, Any], access_token: str
) -> tuple[str, ...]:
    """Organization logins for the account, from the configured orgs endpoint.

    GitHub's GET /user/orgs returns a list of organization objects, each with
    a `login`, and paginates with Link headers; it requires at least the
    user or read:org scope on the access token. The scope is operator
    supplied through the provider's `scopes` entry; no code appends it, so a
    token without it gets a 403 here and fails closed. Every hop must pass
    the same origin guard as the token-bearing endpoints, a repeated next
    URL or more than _MAX_ORG_PAGES pages fails closed, and any other
    failure raises instead of returning a partial list.
    """
    if not provider.orgs_url:
        raise OAuthError(
            f"orgs_url for '{provider.id}' is not configured",
            code="oauth_provider_misconfigured",
        )
    headers = {"Authorization": f"Bearer {access_token}"}
    seen: set[str] = set()
    logins: list[str] = []
    url: str | None = provider.orgs_url
    async with httpx.AsyncClient(timeout=10.0) as client:
        for _page in range(_MAX_ORG_PAGES):
            if url is None:
                break
            if url in seen:
                raise OAuthError(
                    f"organization list for '{provider.id}' repeats a pagination URL",
                    code="oauth_provider_invalid_response",
                )
            seen.add(url)
            if not _endpoint_trusted(provider, doc, url):
                raise OAuthError(
                    f"orgs endpoint for '{provider.id}' is not https on a host the provider names",
                    code="oauth_provider_misconfigured",
                )
            try:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:
                raise OAuthError(
                    f"could not fetch organizations for '{provider.id}' from {url}: "
                    f"{_failure_detail(exc)}",
                    code="oauth_provider_unreachable",
                ) from exc
            if not isinstance(data, list):
                raise OAuthError(
                    f"organization list for '{provider.id}' is not a list",
                    code="oauth_provider_invalid_response",
                )
            for entry in data:
                login = entry.get("login") if isinstance(entry, dict) else None
                if isinstance(login, str) and login.strip():
                    cleaned = login.strip().lower()
                    if cleaned not in logins:
                        logins.append(cleaned)
            url = _next_link(getattr(resp, "headers", None))
            if url is None:
                return tuple(logins)
    raise OAuthError(
        f"organization list for '{provider.id}' exceeds the page limit",
        code="oauth_provider_invalid_response",
    )


# Pinned org_logins contract for provider_restriction_failure: the default
# sentinel means the org check has not run yet (skip it, the callback's
# local phase); None means a check was required but no logins were obtained
# (fail closed as "org"); any other value is the fetched login collection.
_ORG_UNCHECKED = object()


def _claim_str(value: Any) -> str | None:
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


def provider_restriction_failure(
    provider: ProviderConfig, identity: dict[str, Any], org_logins: Any = _ORG_UNCHECKED
) -> str | None:
    """First failing restriction category (domain/hd/tid/org), or None.

    Evaluation order is domain, then hd, then tid, then org, so the
    organization fetch happens only after the cheaper local checks pass.
    The org category follows the pinned sentinel contract above: unchecked
    skips, None or an empty/non-matching collection fails, and no
    configured allowed_github_orgs means no org check at all.
    """
    if provider.allowed_email_domains:
        email = str(identity.get("email") or "")
        domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
        if domain not in provider.allowed_email_domains:
            return "domain"
    if provider.allowed_hd:
        if _claim_str(identity.get("hd")) not in provider.allowed_hd:
            return "hd"
    if provider.allowed_tids:
        if _claim_str(identity.get("tid")) not in provider.allowed_tids:
            return "tid"
    if provider.allowed_github_orgs and org_logins is not _ORG_UNCHECKED:
        if org_logins is None:
            return "org"
        fetched = {
            login.strip().lower()
            for login in org_logins
            if isinstance(login, str) and login.strip()
        }
        if not fetched.intersection(provider.allowed_github_orgs):
            return "org"
    return None


def normalize_identity(
    *, provider_id: str, claims: dict[str, Any] | None, userinfo: dict[str, Any]
) -> dict[str, Any]:
    """subject + email + names from id_token claims merged over userinfo.

    Claims win on key collision: the signed id_token is authoritative over
    the bearer-token userinfo response. GitHub (no OIDC) arrives
    claims-less: sub falls back to userinfo id/login. `email_verified` is
    affirmative-only and read from the source that supplied the email.
    """
    claims_dict = claims if isinstance(claims, dict) else {}
    userinfo_dict = userinfo if isinstance(userinfo, dict) else {}
    merged = {**userinfo_dict, **claims_dict}
    subject = str(merged.get("sub") or merged.get("id") or merged.get("login") or "")
    email = _clean_email(merged.get("email"))
    email_source = claims_dict if _clean_email(claims_dict.get("email")) else userinfo_dict
    if not email:
        # Entra single-tenant responses may carry no email claim: fall back
        # to preferred_username, then upn, first email-shaped string only.
        for key in ("preferred_username", "upn"):
            candidate = merged.get(key)
            if isinstance(candidate, str) and candidate.strip() and "@" in candidate.strip():
                email = candidate.strip()
                email_source = claims_dict if key in claims_dict else userinfo_dict
                break
    if not subject or not email:
        raise OAuthError("provider did not return an email address", code="oauth_email_missing")
    # hd: a signed-claims hd governs, including a present-but-non-string one
    # (None, no fallback, fail closed under a restriction); the profile hd
    # is used only when the signed claims carry no hd key. tid: signed only.
    if "hd" in claims_dict:
        hd = _claim_str(claims_dict.get("hd"))
    else:
        hd = _claim_str(userinfo_dict.get("hd"))
    tid = _claim_str(claims_dict.get("tid"))
    email_verified = _affirmative(email_source.get("email_verified"))
    # Entra ID never sends email_verified. Its optional xms_edov claim says that
    # the domain of the token's `email` claim is verified, so it counts only for
    # that address, only when signed, and never over an explicit email_verified.
    if "email_verified" not in claims_dict and _clean_email(claims_dict.get("email")):
        email_verified = _affirmative(claims_dict.get("xms_edov"))
    name = merged.get("name") or ""
    given = merged.get("given_name")
    family = merged.get("family_name")
    if not given and not family and name:
        parts = str(name).strip().split()
        given, family = (parts[0], " ".join(parts[1:])) if len(parts) > 1 else (parts[0], None)
    return {
        "provider": provider_id,
        "subject": subject,
        "email": email.lower(),
        "email_verified": email_verified,
        "display_name": str(name) if name else None,
        "first_name": str(given) if given else None,
        "last_name": str(family) if family else None,
        "hd": hd,
        "tid": tid,
    }
