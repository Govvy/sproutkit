import { useState } from "react";
import { useCustomMutation } from "@refinedev/core";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import { setPasswordValid } from "./set-password";

/** First-password form for a passwordless account (issue #1872). */
export function SetPasswordCard({ twoFactorEnabled }: { twoFactorEnabled: boolean }) {
  const { t } = useTranslation();
  const { mutateAsync, mutation } = useCustomMutation();
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [code, setCode] = useState("");

  const valid = setPasswordValid(newPw, confirmPw, code, twoFactorEnabled);

  const submit = async () => {
    try {
      await (mutateAsync({
        url: "auth/set-password",
        method: "post",
        values: {
          new_password: newPw,
          ...(twoFactorEnabled && code ? { code } : {}),
        },
        errorNotification: false,
      } as never) as Promise<{ data: unknown }>);
      // All sessions are revoked server-side; the access token is dead.
      // Byte-identical to the change-password handler: LoginPage reads the
      // flag and renders the password-changed badge.
      window.location.assign("/login?password_changed=1");
    } catch (e) {
      toast.error((e as Error)?.message ?? t("common.profile.set_password.failed"));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("common.profile.set_password.title")}</CardTitle>
        <CardDescription>{t("common.profile.set_password.description")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-new">{t("common.profile.set_password.new_password")}</Label>
          <Input
            id="set-new"
            type="password"
            autoComplete="new-password"
            value={newPw}
            onChange={(e) => setNewPw(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-confirm">{t("common.profile.set_password.confirm_password")}</Label>
          <Input
            id="set-confirm"
            type="password"
            autoComplete="new-password"
            value={confirmPw}
            onChange={(e) => setConfirmPw(e.target.value)}
          />
          {confirmPw && newPw !== confirmPw && (
            <p className="text-sm text-destructive">{t("common.profile.set_password.mismatch")}</p>
          )}
        </div>
        {twoFactorEnabled && (
          <div className="flex flex-col gap-2">
            <Label htmlFor="set-code">{t("common.profile.set_password.two_factor_code")}</Label>
            <Input
              id="set-code"
              maxLength={10}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="123456"
            />
          </div>
        )}
        <div>
          <Button onClick={submit} disabled={!valid || mutation.isPending}>
            {t("common.profile.set_password.submit")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
