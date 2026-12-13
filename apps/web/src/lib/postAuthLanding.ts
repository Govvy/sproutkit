import { sameOriginPath } from "./sameOriginPath.ts";

export type ProjectLandingHook = () =>
  | string
  | null
  | undefined
  | Promise<string | null | undefined>;

export async function resolvePostAuthLanding(
  hook?: ProjectLandingHook | null,
): Promise<string> {
  if (!hook) return "/";
  try {
    const raw = await hook();
    if (!raw) return "/";
    const path = sameOriginPath(raw);
    // Root with query/fragment is the home page itself: default, not self-navigation.
    if (!path || path === "/" || path.startsWith("/?") || path.startsWith("/#")) return "/";
    return path;
  } catch (error) {
    console.error("[postAuthLanding] landing hook failed; using /", error);
    return "/";
  }
}

export async function resolveAfterAuthRedirect(input: {
  invitationToken?: string | null;
  recordedDest?: string | null;
  hook?: ProjectLandingHook | null;
}): Promise<string> {
  if (input.invitationToken) {
    return `/invitations/accept?token=${encodeURIComponent(input.invitationToken)}`;
  }
  const recorded = input.recordedDest ? sameOriginPath(input.recordedDest) : null;
  if (recorded) return recorded;
  return resolvePostAuthLanding(input.hook);
}

export type HomeRouteDecision =
  | { type: "dashboard" }
  | { type: "navigate"; to: string };

export async function resolveHomeRoute(input: {
  workspaceCount: number;
  hook?: ProjectLandingHook | null;
}): Promise<HomeRouteDecision> {
  if (input.workspaceCount === 0) return { type: "dashboard" };
  const to = await resolvePostAuthLanding(input.hook);
  return to === "/" ? { type: "dashboard" } : { type: "navigate", to };
}
