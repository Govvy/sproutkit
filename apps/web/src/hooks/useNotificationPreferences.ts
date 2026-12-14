import { useMemo } from "react";
import { useCustom, useCustomMutation } from "@refinedev/core";
import { toast } from "sonner";

import { mergeVisibleNotificationTypes } from "@/lib/notification-types";
import { errorMessage } from "@/utils/errorMessage";

import type {
  NotificationChannel,
  NotificationPreferences,
  NotificationType,
} from "../types";

export const CHANNEL_OPTIONS: Array<{ value: NotificationChannel; label: string }> = [
  { value: "in-app", label: "In-app" },
  { value: "email", label: "Email" },
  { value: "off", label: "Off" },
];

/** Fetch + update notification delivery preferences. Shared by Inbox and profile settings.
 *
 * `baseUrl` targets another member's preferences for callers holding
 * `profile:update`; it defaults to the signed-in user's own. */
export function useNotificationPreferences(
  extraTypes: string[] = [],
  enabled = true,
  baseUrl = "notifications/preferences"
) {
  const { result: prefsResult, query: prefsQuery } = useCustom<NotificationPreferences>({
    url: baseUrl,
    method: "get",
    queryOptions: { enabled },
  });
  // The registry is global (no workspace filter), so plain useCustom like the
  // preferences fetch above. A failure is silent: saved types still render.
  const { result: typesResult } = useCustom<NotificationType[]>({
    url: "notifications/types",
    method: "get",
    queryOptions: { enabled },
    errorNotification: false,
  });
  const { mutateAsync: savePrefsAsync, mutation: savePrefsMutation } =
    useCustomMutation<NotificationPreferences>();
  const saving = savePrefsMutation.isPending;
  const prefs = prefsResult?.data;
  const channels = prefs?.channels ?? {};
  const digestEnabled = prefs?.digest_enabled ?? false;
  const apiTypes = Array.isArray(typesResult?.data) ? typesResult.data : undefined;
  const visibleTypes = useMemo(
    () => mergeVisibleNotificationTypes(apiTypes, extraTypes, Object.keys(channels)),
    [apiTypes, extraTypes, channels],
  );

  const setChannel = async (type: string, channel: NotificationChannel) => {
    try {
      await savePrefsAsync(
        {
          url: baseUrl,
          method: "put",
          values: { channels: { [type]: channel } },
          successNotification: false,
          errorNotification: false,
        },
        { onSuccess: () => prefsQuery.refetch() },
      );
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const setDigest = async (enabled: boolean) => {
    try {
      await savePrefsAsync(
        {
          url: baseUrl,
          method: "put",
          values: { digest_enabled: enabled },
          successNotification: {
            message: enabled ? "Daily digest enabled" : "Daily digest disabled",
            type: "success",
          },
          errorNotification: false,
        },
        { onSuccess: () => prefsQuery.refetch() },
      );
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return { channels, digestEnabled, visibleTypes, saving, setChannel, setDigest };
}
