import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { useCustom, useCustomMutation } from "@refinedev/core";
import { toast } from "sonner";

import { useAuthConfig } from "@/components/AuthConfig";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDate } from "@/components/ui";
import { API_URL, httpClient } from "@/providers/dataProvider";
import type { OAuthIdentity } from "@/types";
import { errorMessage } from "@/utils/errorMessage";

import { identityEmail, parseLinkOutcome, providerLabel } from "./connected-accounts";

export function ConnectedAccountsCard() {
  const { t } = useTranslation();
  const config = useAuthConfig();
  const providers = config?.providers ?? [];
  const list = useCustom<OAuthIdentity[]>({ url: "auth/oauth/identities", method: "get" });
  const rows: OAuthIdentity[] = Array.isArray(list.result?.data)
    ? (list.result.data as OAuthIdentity[])
    : [];
  const { mutateAsync, mutation } = useCustomMutation();
  const [unlinkTarget, setUnlinkTarget] = useState<OAuthIdentity | null>(null);
  const [mintingId, setMintingId] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const outcomeHandled = useRef(false);

  useEffect(() => {
    if (outcomeHandled.current) return;
    const outcome = parseLinkOutcome(searchParams.toString());
    if (!outcome) return;
    // The linked toast names the provider by display name, so it waits for
    // the auth config; a failed config load still resolves non-null.
    if (outcome.kind === "linked" && config === null) return;
    outcomeHandled.current = true;
    if (outcome.kind === "linked") {
      toast.success(
        t("common.profile.connected_accounts.linked_success", {
          provider: providerLabel(providers, outcome.provider),
        }),
      );
    } else {
      const key =
        outcome.error === "already_linked"
          ? "common.profile.connected_accounts.link_error_already_linked"
          : outcome.error === "invalid_token"
            ? "common.profile.connected_accounts.link_error_invalid_token"
            : "common.profile.connected_accounts.link_error_generic";
      toast.error(t(key));
    }
    setSearchParams({}, { replace: true });
  }, [config, providers, searchParams, setSearchParams, t]);

  const startLink = async (providerId: string) => {
    if (mintingId) return;
    setMintingId(providerId);
    try {
      // httpClient at the call site (authProvider precedent): the dataProvider
      // custom path does not forward a per-call CSRF header, and the mint
      // requires X-Requested-With (require_csrf).
      const { data } = await httpClient.post(
        `${API_URL}/auth/oauth/identities/link-token`,
        {},
        { headers: { "X-Requested-With": "XMLHttpRequest" } },
      );
      const token = (data as { link_token?: string }).link_token;
      if (!token) throw new Error("Request failed");
      window.location.assign(
        `${API_URL}/auth/oauth/${encodeURIComponent(providerId)}/authorize?link=${encodeURIComponent(token)}`,
      );
    } catch (e) {
      toast.error(errorMessage(e));
      setMintingId(null);
    }
  };

  const unlink = async () => {
    if (!unlinkTarget) return;
    try {
      await (mutateAsync({
        url: `auth/oauth/identities/${unlinkTarget.id}`,
        method: "delete",
        values: {},
        errorNotification: false,
      } as never) as Promise<unknown>);
      setUnlinkTarget(null);
      toast.success(t("common.profile.connected_accounts.unlink_success"));
      list.query.refetch();
    } catch (e) {
      setUnlinkTarget(null);
      toast.error(errorMessage(e));
    }
  };

  const unlinkEmail = unlinkTarget ? (identityEmail(unlinkTarget.email) ?? t("common.profile.connected_accounts.no_email")) : "";

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("common.profile.connected_accounts.title")}</CardTitle>
        <CardDescription>{t("common.profile.connected_accounts.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        {list.query.isPending ? (
          <p className="text-muted-foreground text-sm">{t("common.profile.connected_accounts.loading")}</p>
        ) : list.query.isError ? (
          <div className="flex flex-col gap-3">
            <p role="alert" className="text-destructive text-sm">
              {t("common.profile.connected_accounts.load_failed")}
            </p>
            <div>
              <Button variant="outline" size="sm" onClick={() => list.query.refetch()}>
                {t("common.profile.connected_accounts.retry")}
              </Button>
            </div>
          </div>
        ) : rows.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("common.profile.connected_accounts.empty")}</p>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("common.profile.connected_accounts.provider")}</TableHead>
                  <TableHead>{t("common.profile.connected_accounts.email")}</TableHead>
                  <TableHead>{t("common.profile.connected_accounts.linked")}</TableHead>
                  <TableHead className="text-right">{t("common.profile.connected_accounts.actions")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell className="font-medium">{providerLabel(providers, row.provider)}</TableCell>
                    <TableCell>{identityEmail(row.email) ?? t("common.profile.connected_accounts.no_email")}</TableCell>
                    <TableCell className="text-muted-foreground whitespace-nowrap">{formatDate(row.created_at)}</TableCell>
                    <TableCell className="text-right">
                      <Button variant="outline" size="sm" onClick={() => setUnlinkTarget(row)}>
                        {t("common.profile.connected_accounts.unlink")}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {providers.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-4">
            {providers.map((p) => (
              <Button
                key={p.id}
                variant="outline"
                size="sm"
                disabled={mintingId !== null}
                onClick={() => startLink(p.id)}
              >
                {t("common.profile.connected_accounts.link_with", { provider: p.display_name })}
              </Button>
            ))}
          </div>
        )}
      </CardContent>

      <Dialog open={unlinkTarget !== null} onOpenChange={(open) => !open && setUnlinkTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {t("common.profile.connected_accounts.unlink_title", {
                provider: unlinkTarget ? providerLabel(providers, unlinkTarget.provider) : "",
              })}
            </DialogTitle>
            <DialogDescription>
              {t("common.profile.connected_accounts.unlink_description", {
                provider: unlinkTarget ? providerLabel(providers, unlinkTarget.provider) : "",
                email: unlinkEmail,
              })}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setUnlinkTarget(null)}>
              {t("common.profile.connected_accounts.cancel")}
            </Button>
            <Button variant="destructive" onClick={unlink} disabled={mutation.isPending}>
              {t("common.profile.connected_accounts.unlink_confirm")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
