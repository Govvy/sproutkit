export type ProjectAccess = "workspace" | "user" | "public";

/**
 * Fail-closed normalization: only the three declared values pass through;
 * absent or unrecognised values become "workspace", the most restrictive
 * guard (issue #1913, FR-002). Accepts the raw seam entry value, typed unknown
 * so adopter entries with no access field or a mistyped one stay safe.
 */
export function normalizeProjectAccess(value: unknown): ProjectAccess {
  if (value === "workspace" || value === "user" || value === "public") return value;
  return "workspace";
}

export type ProjectRouteEntry = { path: string; access?: unknown };

/**
 * Partition project route entries into the three guard buckets by normalized
 * access. Entry shape is the seam contract: a relative `path` (relative to
 * the "/" layout) and an optional access value of any type.
 */
export function partitionProjectRoutes<T extends ProjectRouteEntry>(
  routes: readonly T[],
): { workspace: T[]; user: T[]; public: T[] } {
  const buckets: { workspace: T[]; user: T[]; public: T[] } = {
    workspace: [],
    user: [],
    public: [],
  };
  for (const route of routes) {
    buckets[normalizeProjectAccess(route.access)].push(route);
  }
  return buckets;
}

/** Render a declared relative path absolute: strip leading slashes, prepend one. */
export function toAbsolutePath(path: string): string {
  return `/${path.replace(/^\/+/, "")}`;
}

/**
 * Menu visibility for a project item. "workspace" (and absent/invalid) items
 * need a workspace and keep today's named-permission rule. "user"/"public" items pass for a
 * user holding no workspace (no workspace permission exists to satisfy);
 * with a workspace, the named-permission rule still decides. UI visibility
 * only — the server remains the authority for every endpoint.
 */
export function projectMenuItemVisible(
  item: { access?: unknown; permission: string | null },
  ctx: { hasWorkspace: boolean; permissions: readonly string[] },
): boolean {
  const named = (p: string | null) =>
    p === null || ctx.permissions.includes("*") || ctx.permissions.includes(p);
  if (normalizeProjectAccess(item.access) === "workspace") return ctx.hasWorkspace && named(item.permission);
  if (!ctx.hasWorkspace) return true;
  return named(item.permission);
}
