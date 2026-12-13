/**
 * The active UI locale, in the same order the API resolves a request's locale:
 * saved user locale, then workspace default, then the browser's languages,
 * then `en`. A browser tag matches exactly first, then by its base language
 * (`de-AT` → `de`).
 */
export function resolveLocale(
  candidates: {
    user?: string | null;
    workspace?: string | null;
    browser?: readonly string[];
  },
  supported: readonly string[],
): string {
  for (const saved of [candidates.user, candidates.workspace]) {
    if (saved && supported.includes(saved)) return saved;
  }
  for (const tag of candidates.browser ?? []) {
    if (supported.includes(tag)) return tag;
    const base = tag.split("-")[0];
    if (supported.includes(base)) return base;
  }
  return "en";
}
