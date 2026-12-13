export const DEFAULT_APP_NAME = "SproutKit";

export function resolveAppName(raw: string | undefined): string {
  return raw?.trim() || DEFAULT_APP_NAME;
}

// Web Locks rejects names that start with "-".
export function refreshLockName(raw: string | undefined): string {
  const base = resolveAppName(raw).toLowerCase().replace(/^-+/, "") || DEFAULT_APP_NAME.toLowerCase();
  return `${base}:auth-refresh`;
}
