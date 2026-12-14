import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";

import { type ConsumedCode, OAUTH_CALLBACK_TIMEOUT_MS, oauthCallbackLoginHref, oauthCodeConsumed, oauthExchangeOutcome, oauthLinkedProfileHref } from "./oauth-callback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { afterAuthRedirect, authProvider, seedWorkspace } from "@/providers/authProvider";
import { API_URL, httpClient } from "@/providers/dataProvider";
import { getActiveWorkspaceId, identityStore, lastSigninStore, resetSessionState, setActiveWorkspaceId, tokenStore, workspaceStore } from "@/utils/storage";
import { clearAllCaches, queryClient } from "@/providers/queryClient";

export type AuthConfig = {
  registration_enabled: boolean;
  password_enabled: boolean;
  oauth_enabled: boolean;
  providers: Array<{ id: string; display_name: string }>;
};

let cached: AuthConfig | null = null;

/**
 * Load `/auth/config` with its outcome: `loaded: false` means the fetch
 * failed and `config` is the empty fallback, which callers must not read as a
 * legitimately unconfigured response. Failures are not cached, so the next
 * call retries.
 */
export async function fetchAuthConfigResult(): Promise<{ config: AuthConfig; loaded: boolean }> {
  if (cached) return { config: cached, loaded: true };
  try {
    const { data } = await httpClient.get<AuthConfig>(`${API_URL}/auth/config`);
    cached = data;
    return { config: cached, loaded: true };
  } catch {
    return {
      config: { registration_enabled: false, password_enabled: false, oauth_enabled: false, providers: [] },
      loaded: false,
    };
  }
}

export async function fetchAuthConfig(): Promise<AuthConfig> {
  return (await fetchAuthConfigResult()).config;
}

export function useAuthConfig(): AuthConfig | null {
  const [config, setConfig] = useState<AuthConfig | null>(cached);
  useEffect(() => {
    if (!cached) fetchAuthConfig().then(setConfig);
  }, []);
  return config;
}

export function SsoButtons({
  providers,
  disabled,
  lastUsedProvider,
}: {
  providers: AuthConfig["providers"];
  disabled?: boolean;
  /** Provider id badged as last used; login page only, absent elsewhere. */
  lastUsedProvider?: string | null;
}) {
  const { t } = useTranslation();
  if (!providers.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {providers.map((p) => (
        <div key={p.id} className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            className="flex-1"
            disabled={disabled}
            onClick={() => {
              lastSigninStore.setPending(p.id);
              window.location.assign(`${API_URL}/auth/oauth/${p.id}/authorize`);
            }}
          >
            Continue with {p.display_name}
          </Button>
          {lastUsedProvider === p.id && <Badge variant="secondary">{t("common.auth.last_used")}</Badge>}
        </div>
      ))}
    </div>
  );
}

/** Exchange the one-time OAuth code for tokens, then seed identity/workspace like login. */
export async function exchangeOAuthCode(
  code: string,
): Promise<{ twoFactor?: string; linkedProvider?: string }> {
  let data: {
    two_factor_required?: boolean;
    challenge_token?: string;
    access_token?: string;
    linked?: boolean;
    provider?: string;
  };
  // Clear the outgoing workspace header state before the POST, as
  // postCredentials did: the interceptor reads the active id plus the
  // identity-keyed store fallback synchronously, so an uncleared exchange
  // would carry the outgoing user's X-Workspace-ID. The held identity and
  // workspace selection are snapshotted first and restored for a linked
  // outcome below, so that outcome still attaches to the intact session.
  const heldIdentity = identityStore.get();
  const heldActiveWorkspace = getActiveWorkspaceId();
  const heldLegacyWorkspace = workspaceStore.get();
  resetSessionState();
  try {
    ({ data } = await httpClient.post(`${API_URL}/auth/oauth/token`, {
      code,
      use_cookies: true,
    }));
  } catch (e) {
    resetSessionState();
    throw e;
  }
  // A linked outcome attaches to the session already held in this tab, so it
  // returns before any teardown or token storage. Every other outcome resets
  // the outgoing session state here, once, before the 2FA return below (the
  // 2FA return itself does no reset; pending sign-in method survives a reset).
  const outcome = oauthExchangeOutcome(data);
  if (outcome.linked) {
    if (heldIdentity) identityStore.set(heldIdentity);
    if (heldActiveWorkspace) setActiveWorkspaceId(heldActiveWorkspace);
    if (heldLegacyWorkspace) workspaceStore.set(heldLegacyWorkspace);
    return { linkedProvider: outcome.provider };
  }
  resetSessionState();
  if (data.two_factor_required) return { twoFactor: data.challenge_token as string };
  // Successful exchange completes the parked provider attempt; the 2FA
  // return above leaves pending in place for the 2FA completion to promote.
  lastSigninStore.promotePending();
  clearAllCaches(queryClient);
  // Refresh token is in the HttpOnly cookie; only the access token is stored.
  tokenStore.setTokens(data.access_token as string);
  try {
    const { data: identity } = await httpClient.get(`${API_URL}/auth/me`);
    await seedWorkspace(identity);
  } catch {
    identityStore.clear();
  }
  return {};
}

// Module scope, not the ref below: the ref resets with the component
// instance, and a remount while the URL still carries the code (StrictMode's
// dev double-mount, HMR, the workspace provider's loading gate as the
// identity settles) would exchange the single-use code twice. Stamped with
// the session the exchange produced so the latch cannot outlive that
// session's identity: see oauthCodeConsumed.
//
// A successful exchange keeps its latch: the authorize hop in SsoButtons is a
// hard document load, so a fresh authorization always resets this module, and
// the first instance owns the navigate() — once this guard returns, the later
// instance can no longer exchange or redirect, so its repeat has to be silent.
// Only a failed exchange clears the latch; see the .catch below.
let consumedCode: ConsumedCode | null = null;

const PENDING_STATUS = "Signing you in…";

export function OAuthCallbackPage() {
  const [status, setStatus] = useState(PENDING_STATUS);
  const [timedOut, setTimedOut] = useState(false);
  const pending = status === PENDING_STATUS;
  const navigate = useNavigate();
  // StrictMode runs this effect twice in dev and the code is single-use, so a
  // second exchange would race the first and report an expired code.
  const exchanged = useRef(false);
  useEffect(() => {
    if (exchanged.current) return;
    exchanged.current = true;
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const error = params.get("error");
    if (error) {
      setStatus(error === "registration is disabled" ? "Registration is disabled." : "Sign-in failed.");
      return;
    }
    // Why null can be a repeat and why it is gated on the session: see the JSDoc on oauthCodeConsumed.
    // The retry below runs a fresh authorize, so it carries a fresh single-use code and the latch stays correct.
    if (oauthCodeConsumed(code, consumedCode, tokenStore.getAccess())) return;
    if (!code) {
      setStatus("Missing sign-in code.");
      return;
    }
    consumedCode = { code, session: tokenStore.getAccess() };
    exchangeOAuthCode(code)
      .then(async (res) => {
        if (res.linkedProvider !== undefined) {
          if (consumedCode) consumedCode.session = tokenStore.getAccess();
          navigate(oauthLinkedProfileHref(res.linkedProvider), { replace: true });
          return;
        }
        if (res.twoFactor) {
          window.location.assign(`/login?challenge=${encodeURIComponent(res.twoFactor)}`);
          return;
        }
        // Re-stamp onto the session the exchange just created, so the latch
        // still covers the remount below (the code is gone from the URL by then,
        // and stamping it at exchange time would read as someone else's).
        if (consumedCode) consumedCode.session = tokenStore.getAccess();
        // Client-side: the exchanged access token lives only in memory, so a
        // hard load would drop it and force a /auth/refresh round trip.
        // replace: this URL carries the now-consumed code — Back must not
        // return to it and re-fire the exchange.
        navigate(await afterAuthRedirect(), { replace: true });
      })
      .catch(() => {
        // Failed exchange: the latch is stale, so drop it and let a repeat visit retry.
        consumedCode = null;
        setStatus("Sign-in failed. The code may have expired.");
      });
  }, [navigate]);
  // Bound the pending state: past this the page offers the escape instead of
  // hanging on "Signing you in…", which is otherwise indistinguishable from
  // the guarded repeat path. Terminal states render the escape at once.
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), OAUTH_CALLBACK_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, []);
  void authProvider;
  return (
    <div className="bg-background flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardContent className="flex flex-col items-center gap-4 pt-6 text-center text-sm">
          <p>{timedOut && pending ? "Sign-in is taking longer than expected." : status}</p>
          {(timedOut || !pending) && (
            <Button asChild>
              <Link to={oauthCallbackLoginHref(window.location.search)}>Back to sign-in</Link>
            </Button>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
