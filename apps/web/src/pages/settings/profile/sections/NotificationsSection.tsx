import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { CHANNEL_OPTIONS, useNotificationPreferences } from "@/hooks/useNotificationPreferences";
import { useTargetUserId } from "@/hooks/useProfile";
import type { NotificationChannel } from "@/types";

export function NotificationsSection() {
  // A member editor (users/:id/settings/notifications) writes the target's
  // preferences; the self page keeps using the signed-in user's.
  const targetId = useTargetUserId();
  const { channels, digestEnabled, visibleTypes, saving, setChannel, setDigest } =
    useNotificationPreferences(
      [],
      true,
      targetId ? `users/${targetId}/notification-preferences` : "notifications/preferences"
    );

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Notifications</CardTitle>
          <CardDescription>
            {targetId
              ? "Choose how each notification type reaches this member."
              : "Choose how each notification type reaches you."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {visibleTypes.map((entry) => {
            const t = entry.key;
            return (
              <div key={t} className="flex items-center justify-between gap-4 border-b py-3 last:border-0">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{entry.label}</p>
                  {entry.description && (
                    <p className="text-muted-foreground mt-0.5 text-xs">{entry.description}</p>
                  )}
                </div>
                <Select
                  value={channels[t] ?? "in-app"}
                  disabled={saving}
                  onValueChange={(v) => setChannel(t, v as NotificationChannel)}
                >
                  <SelectTrigger className="h-8 w-32 text-sm">
                    <SelectValue>
                      {CHANNEL_OPTIONS.find((o) => o.value === (channels[t] ?? "in-app"))?.label ??
                        (channels[t] ?? "in-app")}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {CHANNEL_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>
                        {o.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            );
          })}
          <label className="mt-2 flex cursor-pointer items-center gap-2 text-sm text-muted-foreground">
            <input
              type="checkbox"
              checked={digestEnabled}
              disabled={saving}
              onChange={(e) => setDigest(e.target.checked)}
              className="h-3.5 w-3.5 accent-primary"
            />
            Daily digest email (unread summary at 07:00 UTC)
          </label>
        </CardContent>
      </Card>
    </div>
  );
}
