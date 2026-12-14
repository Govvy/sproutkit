"""SSO login via any generic OIDC/OAuth2 provider.

Flow: GET /auth/oauth/{provider}/authorize → provider → GET
/auth/oauth/{provider}/callback?code&state → 302 to
{FRONTEND_URL}/oauth/callback?code=<one-time> → POST /auth/oauth/token.
The two legs are joined by the PKCE verifier kept in the server-side state
entry. The verifier never leaves the server, so a captured authorization code
is not redeemable with the client secret alone. Tokens never sit in URL logs;
the one-time code is single-use, 5-minute TTL, stored in the shared
container cache.
"""

from __future__ import annotations

import logging
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_container, require_session_user, uuid_or_404
from src.api.errors import ApiError, api_error
from src.api.routes.auth import (
    _client_ip,
    _join_single_workspace_best_effort,
    _user_agent,
)
from src.core.dates import iso_or_none
from src.core.security.cookies import (
    OAUTH_LINK_BROWSER_COOKIE_NAME,
    OAUTH_STATE_COOKIE_NAME,
    browser_flow,
    clear_oauth_state_cookie,
    require_csrf,
    set_oauth_link_browser_cookie,
    set_oauth_state_cookie,
    set_refresh_cookie,
)
from src.core.security.ratelimit import get_auth_limiter
from src.db.session import get_db
from src.events.publisher import publish_audit
from src.services.auth import AuthError, AuthService
from src.services.oauth import (
    CODE_TTL_HINT,
    OAuthError,
    _single_line,
    build_authorize_url,
    claims_from_id_token,
    consume_link_token,
    consume_state,
    exchange_code,
    fetch_org_logins,
    fetch_userinfo,
    get_provider,
    mint_link_token,
    normalize_identity,
    provider_restriction_failure,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/oauth", tags=["auth"])


class OAuthTokenRequest(BaseModel):
    code: str
    # Browser opt-in: set the HttpOnly refresh cookie and omit the refresh
    # token from the JSON body (in-memory access token only).
    use_cookies: bool = False


def _redirect_uri(request: Request, provider_id: str) -> str:
    """Absolute callback URL registered with the provider for this deployment."""
    return f"{request.base_url}api/v1/auth/oauth/{provider_id}/callback".rstrip("/")


def _frontend_callback(code: str) -> str:
    from src.settings import settings

    return f"{settings.frontend_url.rstrip('/')}/oauth/callback?code={code}"


ALLOWED_OAUTH_ERRORS = frozenset(
    {
        "missing code or state",
        "invalid or expired state",
        "invalid or expired link token",
        "sign-in failed",
        "registration is disabled",
        "this sign-in is already linked to another account",
    }
)


def _masked_oauth_error(detail: str) -> str:
    return detail if detail in ALLOWED_OAUTH_ERRORS else "sign-in failed"


def _error_redirect(detail: str) -> RedirectResponse:
    from src.settings import settings

    base = settings.frontend_url.rstrip("/")
    return RedirectResponse(f"{base}/login?error={_masked_oauth_error(detail)}", status_code=302)


def _link_error_redirect(detail: str) -> RedirectResponse:
    from src.settings import settings

    base = settings.frontend_url.rstrip("/")
    path = "/settings/profile/security"
    return RedirectResponse(f"{base}{path}?error={_masked_oauth_error(detail)}", status_code=302)


async def _audit_oauth_exit(
    container,
    request: Request,
    *,
    provider_id: str,
    action: str,
    reason: str,
    identity: dict | None = None,
    user_id: str | None = None,
) -> None:
    """One rejection/failure audit for an identity-bearing callback exit.

    Details carry only the provider, the internal reason category, and the
    claimed email/subject when an identity was established — never a
    configured allowlist value. Best-effort: a publish failure is logged
    and swallowed so it cannot mask the redirect or turn a 302 into a 500.
    """
    details: dict[str, str] = {"provider": provider_id, "reason": reason}
    if identity:
        if identity.get("email"):
            details["email"] = str(identity["email"])
        if identity.get("subject"):
            details["subject"] = str(identity["subject"])
    known_user = str(user_id) if user_id else None
    try:
        await publish_audit(
            container.bus,
            workspace_id=None,
            resource_type="user",
            resource_id=known_user or str(uuid.uuid4()),
            action=action,
            actor_user_id=known_user,
            details=details,
            ip_address=_client_ip(request),
        )
    except Exception as exc:
        logger.warning(
            "oauth audit publish failed provider=%s: %s",
            _single_line(provider_id),
            _single_line(exc),
        )


def _cleared(response: Response) -> Response:
    clear_oauth_state_cookie(response)
    return response


@router.post("/identities/link-token", status_code=201)
async def oauth_link_token(
    request: Request,
    response: Response,
    user=Depends(require_session_user),
):
    """Mint the single-use ticket the settings page hands to /authorize."""
    get_auth_limiter().check(f"oauth:{_client_ip(request) or 'unknown'}:link")
    # Minting the ticket commits the caller to the link and the flow ends in
    # a redirect, so a cross-site POST here would be invisible to the
    # victim's session.
    require_csrf(request)
    container = get_container(request)
    token, browser_secret = mint_link_token(container.cache, user.id)
    set_oauth_link_browser_cookie(response, browser_secret, request=request)
    return {"link_token": token}


@router.get("/identities")
async def oauth_identities(
    response: Response,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_session_user),
):
    """OAuth identities linked to the signed-in user, fixed server order."""
    rows = await AuthService(db).list_oauth_identities(user.id)
    response.headers["X-Total-Count"] = str(len(rows))
    return [
        {
            "id": row.id,
            "provider": row.provider,
            "email": row.email,
            "created_at": iso_or_none(row.created_at),
        }
        for row in rows
    ]


@router.delete("/identities/{link_id}", status_code=204)
async def oauth_unlink(
    link_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_session_user),
):
    container = get_container(request)
    uuid_or_404(link_id, "OAuth identity")
    try:
        await AuthService(db, container.bus).unlink_oauth_identity(user_id=user.id, link_id=link_id)
    except AuthError as exc:
        status_code = (
            status.HTTP_409_CONFLICT
            if exc.code == "oauth_last_sign_in_method"
            else status.HTTP_404_NOT_FOUND
        )
        raise api_error(status_code, exc) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{provider_id}/authorize")
async def oauth_authorize(provider_id: str, request: Request):
    from src.services.oauth import _discovery

    get_auth_limiter().check(f"oauth:{_client_ip(request) or 'unknown'}:{provider_id}")
    container = get_container(request)
    try:
        provider = get_provider(provider_id)
    except OAuthError as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    # ?link=<token> attaches the identity to an already-signed-in user
    # instead of running the sign-in branch in the callback. The token is
    # consumed here, at authorization start, so a replay cannot reuse it.
    link_user_id = None
    raw_link = request.query_params.get("link")
    if raw_link:
        try:
            link_user_id = consume_link_token(
                container.cache,
                raw_link,
                request.cookies.get(OAUTH_LINK_BROWSER_COOKIE_NAME),
            )
        except OAuthError:
            return _link_error_redirect("invalid or expired link token")
    try:
        doc = await _discovery(provider, container.cache)
        url, browser_token = build_authorize_url(
            provider,
            doc,
            container.cache,
            _redirect_uri(request, provider_id),
            link_user_id=link_user_id,
        )
    except OAuthError as exc:
        raise api_error(status.HTTP_502_BAD_GATEWAY, exc) from None
    response = RedirectResponse(url, status_code=302)
    set_oauth_state_cookie(response, browser_token, request=request)
    return response


@router.get("/{provider_id}/callback")
async def oauth_callback(
    provider_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    # Failed callbacks charge this bucket; a successful callback (including
    # the second-factor park) does not. See src/core/security/ratelimit.py.
    limiter = get_auth_limiter()
    key = f"oauth:{_client_ip(request) or 'unknown'}:{provider_id}"
    limiter.check(key)
    container = get_container(request)
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    if not code or not state:
        limiter.fail(key)
        return _cleared(_error_redirect("missing code or state"))
    try:
        saved = consume_state(container.cache, state)
    except OAuthError:
        limiter.fail(key)
        return _cleared(_error_redirect("invalid or expired state"))
    if saved.get("provider") != provider_id:
        limiter.fail(key)
        if saved.get("link_user_id"):
            return _cleared(_link_error_redirect("invalid or expired state"))
        return _cleared(_error_redirect("invalid or expired state"))
    supplied = request.cookies.get(OAUTH_STATE_COOKIE_NAME)
    if not supplied or not secrets.compare_digest(
        supplied.encode(), saved["browser_token"].encode()
    ):
        limiter.fail(key)
        if saved.get("link_user_id"):
            return _cleared(_link_error_redirect("invalid or expired state"))
        return _cleared(_error_redirect("invalid or expired state"))
    redirect_uri = saved.get("redirect_uri") or _redirect_uri(request, provider_id)
    identity: dict | None = None
    restriction_reason: str | None = None
    try:
        provider = get_provider(provider_id)
        from src.services.oauth import _discovery

        doc = await _discovery(provider, container.cache)
        tokens = await exchange_code(
            provider,
            doc,
            code=code,
            redirect_uri=redirect_uri,
            code_verifier=saved["code_verifier"],
        )
        claims = None
        if tokens.get("id_token"):
            claims = await claims_from_id_token(
                provider,
                doc,
                tokens["id_token"],
                container.cache,
                expected_nonce=saved["nonce"],
            )
            # A provider that sent an id_token and whose token was refused has
            # failed the issuer pin; the userinfo response is not a fallback for
            # it. Providers with no id_token (GitHub) never reach this.
            if claims is None:
                raise OAuthError("id_token could not be verified")
        userinfo = {}
        if tokens.get("access_token"):
            userinfo = await fetch_userinfo(provider, doc, tokens["access_token"])
        identity = normalize_identity(provider_id=provider_id, claims=claims, userinfo=userinfo)
        # Restrictions run after identity verification and before any
        # provisioning, linking, or returning-user shortcut. Local
        # categories first (org check unchecked, no fetch); only then,
        # when orgs are configured, fetch logins and re-check. A configured
        # org restriction with no orgs_url or no access token passes None
        # logins, which the pinned contract fails closed as "org".
        restriction_reason = provider_restriction_failure(provider, identity)
        if restriction_reason is None and provider.allowed_github_orgs:
            if tokens.get("access_token") and provider.orgs_url:
                org_logins = await fetch_org_logins(provider, doc, tokens["access_token"])
                restriction_reason = provider_restriction_failure(provider, identity, org_logins)
            else:
                restriction_reason = provider_restriction_failure(provider, identity, None)
        if restriction_reason is not None:
            raise OAuthError(
                f"sign-in refused by provider policy: {restriction_reason}",
                code="oauth_provider_restricted",
            )
    except OAuthError as exc:
        # provider_id is the percent-decoded path param and exc can embed it,
        # so both get the same control-char flattening as the service logs.
        logger.warning(
            "oauth callback failed provider=%s: %s",
            _single_line(provider_id),
            _single_line(exc),
        )
        if restriction_reason is not None:
            await _audit_oauth_exit(
                container,
                request,
                provider_id=provider_id,
                action="user.oauth_sign_in_rejected",
                reason=restriction_reason,
                identity=identity,
            )
        else:
            await _audit_oauth_exit(
                container,
                request,
                provider_id=provider_id,
                action="user.oauth_sign_in_failed",
                reason="failure",
                identity=identity,
            )
        limiter.fail(key)
        if saved.get("link_user_id"):
            return _cleared(_link_error_redirect("sign-in failed"))
        return _cleared(_error_redirect("sign-in failed"))
    service = AuthService(db, container.bus)
    link_user_id = saved.get("link_user_id")
    if link_user_id:
        # Link mode: decided only by the server-side state entry, before
        # upsert_oauth_user, so the flow never reaches email-based lookup or
        # auto-linking, creates no user, and issues no tokens. Every failure
        # funnels through _link_error_redirect: the already-linked message is
        # allowlisted, anything else (missing/inactive target) masks to the
        # generic "sign-in failed". Exactly one limiter.fail() per failure.
        try:
            await service.link_oauth_identity(
                user_id=link_user_id,
                provider=identity["provider"],
                subject=identity["subject"],
                email=identity["email"],
            )
        except AuthError as exc:
            logger.info(
                "oauth link rejected provider=%s: %s",
                _single_line(provider_id),
                _single_line(exc),
            )
            limiter.fail(key)
            return _cleared(_link_error_redirect(str(exc)))
        one_time = secrets.token_urlsafe(32)
        container.cache.set(
            CODE_TTL_HINT + one_time,
            {"type": "linked", "provider": provider_id},
        )
        return _cleared(RedirectResponse(_frontend_callback(one_time), status_code=302))
    try:
        user = await service.upsert_oauth_user(
            provider=identity["provider"],
            subject=identity["subject"],
            email=identity["email"],
            display_name=identity["display_name"],
            first_name=identity["first_name"],
            last_name=identity["last_name"],
            allow_signup=provider.allow_signup,
            email_verified=identity["email_verified"],
        )
    except OAuthError as exc:
        logger.warning(
            "oauth callback failed provider=%s: %s",
            _single_line(provider_id),
            _single_line(exc),
        )
        await _audit_oauth_exit(
            container,
            request,
            provider_id=provider_id,
            action="user.oauth_sign_in_failed",
            reason="failure",
            identity=identity,
        )
        limiter.fail(key)
        return _cleared(_error_redirect("sign-in failed"))
    except AuthError as exc:
        logger.info(
            "oauth signup rejected provider=%s: %s",
            _single_line(provider_id),
            _single_line(exc),
        )
        if getattr(exc, "code", None) == "registration_disabled":
            await _audit_oauth_exit(
                container,
                request,
                provider_id=provider_id,
                action="user.oauth_sign_in_rejected",
                reason="signup",
                identity=identity,
            )
        else:
            await _audit_oauth_exit(
                container,
                request,
                provider_id=provider_id,
                action="user.oauth_sign_in_failed",
                reason="failure",
                identity=identity,
            )
        limiter.fail(key)
        return _cleared(_error_redirect("registration is disabled"))
    # Capture the id before the join: a failed join rolls back and expires
    # every loaded instance, so reading user.id afterwards would lazy-load.
    known_user_id = str(user.id)
    # Join before the 2FA branch and before issue_tokens, as POST /auth/login
    # does. A failed join stays log-only and the 302 happens either way; the
    # helper can hand back a re-read instance, so bind it and read from that.
    try:
        user = await _join_single_workspace_best_effort(db, container, user)
    except HTTPException as exc:
        # The helper's "account no longer exists" guard (auth.py) is the
        # only HTTPException it raises; anything else must not be masked.
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        await _audit_oauth_exit(
            container,
            request,
            provider_id=provider_id,
            action="user.oauth_sign_in_failed",
            reason="failure",
            identity=identity,
            user_id=known_user_id,
        )
        limiter.fail(key)
        return _cleared(_error_redirect("sign-in failed"))
    if user.totp_enabled:
        # Passwordless SSO still honors 2FA: park the user id behind the
        # one-time code and let the frontend complete the challenge.
        one_time = secrets.token_urlsafe(32)
        container.cache.set(
            CODE_TTL_HINT + one_time,
            {"type": "2fa", "user_id": user.id},
        )
        return _cleared(RedirectResponse(_frontend_callback(one_time), status_code=302))
    try:
        pair = await service.issue_tokens(
            user, ip_address=_client_ip(request), user_agent=_user_agent(request)
        )
    except Exception:
        logger.exception("oauth token issue failed user=%s", user.id)
        await _audit_oauth_exit(
            container,
            request,
            provider_id=provider_id,
            action="user.oauth_sign_in_failed",
            reason="failure",
            identity=identity,
            user_id=known_user_id,
        )
        limiter.fail(key)
        return _cleared(_error_redirect("sign-in failed"))
    one_time = secrets.token_urlsafe(32)
    container.cache.set(
        CODE_TTL_HINT + one_time,
        {"type": "tokens", "access_token": pair.access_token, "refresh_token": pair.refresh_token},
    )
    return _cleared(RedirectResponse(_frontend_callback(one_time), status_code=302))


@router.post("/token")
async def oauth_token(
    body: OAuthTokenRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    get_auth_limiter().check(f"oauth:{_client_ip(request) or 'unknown'}:token")
    container = get_container(request)
    entry = container.cache.get(CODE_TTL_HINT + body.code)
    if entry is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "invalid or expired code", code="oauth_code_invalid"
        )
    container.cache.delete(CODE_TTL_HINT + body.code)
    if not isinstance(entry, dict):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "invalid or expired code", code="oauth_code_invalid"
        )
    if entry.get("type") == "linked":
        return {"linked": True, "provider": entry.get("provider")}
    if entry.get("type") == "2fa":
        from src.services.two_factor import TwoFactorService

        challenge = TwoFactorService(
            db,
            container.cipher,
            container.bus,
        ).issue_challenge(entry["user_id"])
        return {"challenge_token": challenge, "two_factor_required": True}
    if browser_flow(request, body):
        # The callback parked a minted refresh token in the cache entry; move
        # it into the HttpOnly cookie so JS only ever sees the access token.
        if entry.get("refresh_token"):
            set_refresh_cookie(response, entry["refresh_token"], request=request)
        return {
            "access_token": entry.get("access_token"),
            "token_type": "Bearer",
        }
    return {
        "access_token": entry.get("access_token"),
        "refresh_token": entry.get("refresh_token"),
        "token_type": "Bearer",
    }
