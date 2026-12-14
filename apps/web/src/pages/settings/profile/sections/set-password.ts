import type { Identity } from "@/types";

/**
 * True only once /me has answered with an explicit `password_set: false`.
 * While identity is loading (or the field is absent) the section keeps
 * showing today's change-password form until the response lands.
 */
export function passwordlessFromIdentity(identity: Identity | null | undefined): boolean {
  return identity?.password_set === false;
}

/**
 * Client-side UX mirror of the server policy (8..72, code 6+ when 2FA is
 * on) — the server re-validates; this only gates the submit button, exactly
 * as the change form's `changeValid` does minus the current password.
 * The 72 bound mirrors `Field(min_length=8, max_length=72)` on
 * `SetPasswordRequest` in `apps/api/src/schemas/api.py`; keep in sync.
 */
export function setPasswordValid(
  newPassword: string,
  confirmPassword: string,
  code: string,
  twoFactorEnabled: boolean,
): boolean {
  return (
    newPassword.length >= 8 &&
    newPassword.length <= 72 &&
    confirmPassword.length >= 8 &&
    newPassword === confirmPassword &&
    (!twoFactorEnabled || code.length >= 6)
  );
}
