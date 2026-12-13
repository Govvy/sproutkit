import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SsoButtons, fetchAuthConfigResult, type AuthConfig } from "@/components/AuthConfig";
import { afterAuthRedirect, authProvider, seedWorkspace } from "@/providers/authProvider";
import { API_URL, httpClient } from "@/providers/dataProvider";
import { identityStore, lastSigninStore, PASSWORD_SIGNIN_METHOD, tokenStore } from "@/utils/storage";
import { postCredentials } from "@/utils/credentialPost";
import { clearAllCaches, queryClient } from "@/providers/queryClient";

export function LoginPage() {
  const { t } = useTranslation();
  const [pending, setPending] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [lastUsed, setLastUsed] = useState<string | null>(null);
  const [passwordChanged, setPasswordChanged] = useState(false);
  const codeRef = useRef<HTMLInputElement>(null);
  // Client-side on purpose: the access token exists only in module memory
  // (tokenStore), so a hard load would drop it and make the new document
  // re-authenticate through /auth/refresh.
  const navigate = useNavigate();

  useEffect(() => {
    // Resolve the badge only against a successfully loaded config: a failed
    // fetch reads as no providers, which would clear a still-valid stored
    // method (resolveBadge retains the key when configLoaded is false).
    fetchAuthConfigResult().then(({ config: cfg, loaded }) => {
      setConfig(cfg);
      setLastUsed(
        lastSigninStore.resolveBadge({
          passwordEnabled: cfg.password_enabled,
          providerIds: cfg.providers.map((p) => p.id),
          configLoaded: loaded,
        }),
      );
    });
    const params = new URLSearchParams(window.location.search);
    const challengeParam = params.get("challenge");
    if (challengeParam) setChallenge(challengeParam);
    const err = params.get("error");
    if (err) setError(err === "registration is disabled" ? "Registration is disabled." : "Sign-in failed.");
    // Set by the change-password redirect: that flow revokes every session,
    // so the user lands here instead of staying on the settings page.
    if (params.get("password_changed") === "1") setPasswordChanged(true);
  }, []);

  useEffect(() => {
    if (challenge) codeRef.current?.focus();
  }, [challenge]);

  // Same reset + workspace seed as authProvider.login, except the reset runs in
  // postCredentials() ahead of the POST, so the verify request is not scoped to
  // the outgoing session. The app must still mount with a workspace selected or
  // the identity query settles behind a blank gate.
  // Access token only — the refresh token lives in the HttpOnly cookie.
  const storeTokens = async (tokens: { access_token: string }) => {
    clearAllCaches(queryClient);
    tokenStore.setTokens(tokens.access_token);
    try {
      const { data: identity } = await httpClient.get(`${API_URL}/auth/me`);
      await seedWorkspace(identity);
    } catch {
      identityStore.clear();
    }
  };

  // Call authProvider directly instead of useLogin: refine's useLogin shows
  // an error toast for every success:false result, which would leak the
  // challenge token and never reach a per-call onError branch.
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (challenge) {
      setPending(true);
      try {
        const { data } = await postCredentials(() =>
          httpClient.post(`${API_URL}/auth/2fa/login`, {
            challenge_token: challenge,
            code,
            use_cookies: true,
          }),
        );
        await storeTokens(data);
        // Parked provider pending wins; password-originated 2FA pending is
        // "password" (set below), so both completions badge their origin.
        lastSigninStore.completePendingOrPassword();
        // replace: Back must not return to a spent sign-in form.
        navigate(await afterAuthRedirect(), { replace: true });
      } catch {
        // The challenge survives a wrong code (the API consumes it only on
        // success), so stay on the code form for a retry with the same token.
        setCode("");
        setError("Verification failed. Try again.");
        codeRef.current?.focus();
      } finally {
        setPending(false);
      }
      return;
    }
    // Record the attempt origin before the outcome: a 2FA challenge from
    // this submit must complete as password, overwriting any stale pending
    // from a cancelled provider attempt. Pending alone never badges.
    lastSigninStore.setPending(PASSWORD_SIGNIN_METHOD);
    setPending(true);
    try {
      const res = await authProvider.login({ email, password });
      if (res.success) {
        lastSigninStore.set(PASSWORD_SIGNIN_METHOD);
        navigate(res.redirectTo ?? "/", { replace: true });
        return;
      }
      // 2FA challenge arrives as "2fa_required:<token>" (see authProvider).
      const msg = (res.error as Error)?.message ?? "";
      const prefix = "2fa_required:";
      if (msg.startsWith(prefix)) {
        setChallenge(msg.slice(prefix.length));
        setError(null);
      } else {
        setError(msg || "Login failed");
      }
    } finally {
      setPending(false);
    }
  };

  const passwordEnabled = config?.password_enabled ?? true;
  const ssoProviders = config?.providers ?? [];
  const lastUsedProvider = lastUsed && lastUsed !== PASSWORD_SIGNIN_METHOD ? lastUsed : null;
  const registrationEnabled = config?.registration_enabled ?? true;

  return (
    <div className="bg-background flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <img src="/sproutkit-logo.svg" alt={import.meta.env.VITE_APP_NAME} className="mx-auto mb-2 w-48" />
          <CardDescription>Sign in to your account</CardDescription>
          {passwordChanged && (
            <Badge variant="success" className="mt-2 w-fit self-center bg-green-800 hover:bg-green-900">
              Password changed — sign in with your new password
            </Badge>
          )}
        </CardHeader>
        <CardContent>
          {ssoProviders.length > 0 && !challenge && (
            <div className="mb-4">
              <SsoButtons providers={ssoProviders} disabled={pending} lastUsedProvider={lastUsedProvider} />
            </div>
          )}
          {(!passwordEnabled && ssoProviders.length > 0 && !challenge) ? null : (
          <>
          {challenge ? (
            <form onSubmit={submit} className="flex flex-col gap-4">
              <p className="text-muted-foreground text-sm">
                Enter the 6-digit code from your authenticator app (or a backup code).
              </p>
              <div className="flex flex-col gap-2">
                <Label htmlFor="code">Two-factor code</Label>
                <Input
                  id="code"
                  ref={codeRef}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="123456"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  required
                />
              </div>
              {error && <p className="text-destructive text-sm">{error}</p>}
              <Button type="submit" disabled={pending || !code}>
                Verify
              </Button>
              <Button type="button" variant="ghost" onClick={() => { setChallenge(null); setCode(""); }}>
                Back
              </Button>
            </form>
          ) : (
            <form onSubmit={submit} className="flex flex-col gap-4">
              <div className="flex flex-col gap-2">
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  autoFocus
                  type="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="password">Password</Label>
                <Input
                  id="password"
                  type="password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              {error && <p className="text-destructive text-sm">{error}</p>}
              <div className="flex items-center gap-2">
                <Button type="submit" disabled={pending} className="flex-1">
                  {pending ? "Signing in…" : "Sign in"}
                </Button>
                {lastUsed === PASSWORD_SIGNIN_METHOD && (
                  <Badge variant="secondary">{t("common.auth.last_used")}</Badge>
                )}
              </div>
              <p className="text-muted-foreground text-center text-sm">
                <Link to="/forgot-password" className="text-primary underline underline-offset-4">
                  Forgot password?
                </Link>
              </p>
            </form>
          )}
          </>
          )}
        </CardContent>
        {registrationEnabled && (
        <CardFooter className="justify-center">
          <p className="text-muted-foreground text-sm">
            No account?{" "}
            <Link to="/register" className="text-primary underline underline-offset-4">
              Register
            </Link>
          </p>
        </CardFooter>
        )}
      </Card>
    </div>
  );
}
