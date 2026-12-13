import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import { pseudoCatalog, type Catalog } from "./pseudo";
import { resolveLocale } from "./resolve";

/**
 * UI text catalogs: `locales/<lng>/<domain>.json`, merged under the domain so
 * keys read `<domain>.<feature>.<name>` (`common.not_found.title`). Adding a
 * language is adding its folder; it is picked up here with no code change.
 *
 * ponytail: every catalog is bundled eagerly. Ceiling: bundle size grows with
 * each language. Upgrade path: `import.meta.glob` without `eager` plus
 * i18next's resource-backend hook to load a language on first use.
 */
const files = import.meta.glob<Catalog>("./locales/*/*.json", { eager: true, import: "default" });

const resources: Record<string, { translation: Catalog }> = {};
for (const [path, catalog] of Object.entries(files)) {
  const [, lng, domain] = path.match(/\.\/locales\/([^/]+)\/([^/]+)\.json$/) ?? [];
  resources[lng] ??= { translation: {} };
  resources[lng].translation[domain] = catalog;
}

/** Generated from `en`, so it never drifts from the source text. */
export const PSEUDO_LOCALE = "en-XA";
resources[PSEUDO_LOCALE] = { translation: pseudoCatalog(resources.en.translation) };

export const SUPPORTED_LOCALES: readonly string[] = Object.keys(resources);

export function browserLocale(): string {
  return resolveLocale({ browser: navigator.languages }, SUPPORTED_LOCALES);
}

function applyDocumentLocale(lng: string) {
  document.documentElement.lang = lng;
  document.documentElement.dir = i18n.dir(lng);
}

i18n.on("languageChanged", applyDocumentLocale);

void i18n.use(initReactI18next).init({
  resources,
  lng: browserLocale(),
  fallbackLng: "en",
  supportedLngs: [...SUPPORTED_LOCALES],
  // React escapes rendered text already.
  interpolation: { escapeValue: false },
  // Production shows the `en` fallback. Development and the e2e suite (which
  // runs the dev server) log an error that `e2e/fixtures.ts` turns into a
  // failed test.
  saveMissing: import.meta.env.DEV,
  missingKeyHandler: (lngs, _ns, key) => {
    console.error(`[i18n] missing key "${key}" for ${lngs.join(", ")}`);
  },
});

export default i18n;
