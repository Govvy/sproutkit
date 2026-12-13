import { useLayoutEffect } from "react";
import { useGetIdentity } from "@refinedev/core";

import { IDENTITY_QUERY_OPTIONS, useWorkspace } from "@/contexts/WorkspaceContext";
import type { Identity } from "@/types";

import i18n, { SUPPORTED_LOCALES, browserLocale } from "./index";
import { resolveLocale } from "./resolve";

/**
 * Applies the signed-in user's locale. Mounted inside `AppLayout`, not
 * `WorkspaceProvider`: an identity observer in the provider wedges the
 * identity query (see `WorkspaceContext.tsx`). A layout effect, so the first
 * paint is already in the resolved language.
 */
export function LocaleSync() {
  const { data: identity } = useGetIdentity<Identity>({ queryOptions: IDENTITY_QUERY_OPTIONS });
  const { workspace } = useWorkspace();
  const lng = resolveLocale(
    {
      user: identity?.profile?.locale,
      workspace: workspace?.default_locale,
      browser: navigator.languages,
    },
    SUPPORTED_LOCALES,
  );
  useLayoutEffect(() => {
    if (i18n.language !== lng) void i18n.changeLanguage(lng);
  }, [lng]);
  // Signed out (the layout unmounts), a user's saved locale no longer applies.
  useLayoutEffect(() => () => void i18n.changeLanguage(browserLocale()), []);
  return null;
}
