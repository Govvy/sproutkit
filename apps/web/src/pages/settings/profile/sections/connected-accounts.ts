export type LinkOutcome =
  | { kind: "linked"; provider: string }
  | { kind: "error"; error: "already_linked" | "invalid_token" | "generic" };

export function identityEmail(email: string | null | undefined): string | null {
  const trimmed = email?.trim() ?? "";
  return trimmed ? trimmed : null;
}

export function providerLabel(
  providers: Array<{ id: string; display_name: string }>,
  providerId: string,
): string {
  return providers.find((p) => p.id === providerId)?.display_name || providerId;
}

export function parseLinkOutcome(search: string): LinkOutcome | null {
  const params = new URLSearchParams(search);
  const error = params.get("error");
  if (error !== null) {
    if (error === "this sign-in is already linked to another account") {
      return { kind: "error", error: "already_linked" };
    }
    if (error === "invalid or expired link token") {
      return { kind: "error", error: "invalid_token" };
    }
    return { kind: "error", error: "generic" };
  }
  const linked = params.get("linked");
  if (linked !== null) return { kind: "linked", provider: linked };
  return null;
}
