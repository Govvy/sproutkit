import { useLayoutEffect, useReducer, useRef } from "react";
import { useCan, useGetIdentity, useList } from "@refinedev/core";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { CheckCircle2, Circle, X } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { NoWorkspaceCard } from "@/components/NoWorkspaceCard";
import { WorkspaceSearch } from "@/components/WorkspaceSearch";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { onboardingStore } from "@/utils/storage";
import { setupSteps, type SetupStep } from "./setup-steps";
import { IDENTITY_QUERY_OPTIONS } from "../contexts/WorkspaceContext";
import type { ApiKey, Identity, Invitation } from "../types";

function Step({ done, title, hint, to, cta }: SetupStep) {
  return (
    <div className="flex items-center justify-between gap-4 py-2">
      <div className="flex items-start gap-3">
        {done ? (
          <CheckCircle2 className="mt-0.5 h-5 w-5 text-green-600" />
        ) : (
          <Circle className="mt-0.5 h-5 w-5 text-muted-foreground" />
        )}
        <div>
          <p className="font-medium">{title}</p>
          <p className="text-muted-foreground text-sm">{hint}</p>
        </div>
      </div>
      {!done && (
        <Link to={to}>
          <Button variant="outline" size="sm">{cta}</Button>
        </Link>
      )}
    </div>
  );
}

export function DashboardPage() {
  const { workspace } = useWorkspace();
  const { data: identity } = useGetIdentity<Identity>({ queryOptions: IDENTITY_QUERY_OPTIONS });
  // Dismissal is read from the store every render; force() only triggers a
  // re-render after dismiss. No dismissed state is kept, so switching
  // workspaces can never show a stale dismissal from another workspace.
  const [, force] = useReducer((x: number) => x + 1, 0);
  // Restoring unmounts the button while it holds focus, which drops focus to
  // <body> and tells a screen reader nothing. Move focus to the card heading
  // in the commit that brings the card back.
  const restoreHeading = useRef<HTMLHeadingElement>(null);
  const focusHeadingOnRender = useRef(false);
  useLayoutEffect(() => {
    if (!focusHeadingOnRender.current) return;
    focusHeadingOnRender.current = false;
    restoreHeading.current?.focus();
  });
  const onboardingDismissed = workspace
    ? onboardingStore.isDismissed(workspace.id, identity?.id)
    : false;
  // Workspace-wide switch (workspace:update): off hides the card for everyone,
  // including users who never dismissed it. A user's own dismissal is
  // deliberately not cleared when this is switched back on — it is their
  // choice, and the flag exists to control what new users are shown.
  const onboardingOffForWorkspace = workspace?.onboarding_enabled === false;
  const { data: canInvite } = useCan({ resource: "invitations", action: "create" });
  const { data: canReadMembers } = useCan({ resource: "members", action: "list" });
  const { data: canReadInbox } = useCan({ resource: "messages", action: "list" });
  const { data: canCreateKey } = useCan({ resource: "api-keys", action: "create" });
  const { data: canReadKeys } = useCan({ resource: "api-keys", action: "list" });
  // The key step needs both permissions: its progress is read from the key
  // list, so a custom role holding `apikey:create` without `apikey:read` could
  // never complete it and its count request would come back 403.
  const canTrackKeyStep = canCreateKey?.can === true && canReadKeys?.can === true;
  const { result: keysResult } = useList<ApiKey>({
    resource: "api-keys",
    // The count only decides this card's key step, so it is fetched only when
    // that step is one the user has.
    queryOptions: { enabled: !!workspace && canTrackKeyStep },
  });
  const { result: invitationsResult } = useList<Invitation>({
    resource: "invitations",
    queryOptions: { enabled: !!workspace && !!canInvite?.can },
  });

  if (!workspace) {
    return <NoWorkspaceCard single={identity?.single_workspace === true} />;
  }

  const keys = keysResult?.data ?? [];
  const invitations = invitationsResult?.data ?? [];
  // ponytail: step progress is derived per render; only dismissal persists (onboardingStore). Add a tour store when onboarding grows past 3 steps.
  const steps = setupSteps({
    canInvite: canInvite?.can,
    invitationCount: invitations.length,
    canTrackKeyStep,
    apiKeyCount: keys.length,
  });
  // Progress is read over the steps this user has, so an empty list (nothing
  // they may do) completes the card as surely as every step being finished.
  const allDone = steps.every((s) => s.done);
  // While a permission is still loading the step list is empty, which reads as
  // "nothing to do" and would take the card and its restore button down for a
  // render before either belongs there.
  const setupResolved =
    canInvite?.can !== undefined &&
    canCreateKey?.can !== undefined &&
    canReadKeys?.can !== undefined;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">{workspace?.name ?? "Workspace"}</h1>
          <p className="text-muted-foreground mt-1">
            Manage your team and collaborate effectively.
          </p>
        </div>
        {/* The card is hidden by four independent reasons (its step list not
            settled yet, all steps done, the caller's own dismissal, the
            workspace flag). Restore shows only when the caller's dismissal is
            the sole reason it is gone. */}
        {onboardingDismissed && setupResolved && !allDone && !onboardingOffForWorkspace && (
          <Button
            variant="ghost"
            size="sm"
            className="shrink-0"
            onClick={() => {
              if (workspace) onboardingStore.clear(workspace.id, identity?.id);
              focusHeadingOnRender.current = true;
              force();
            }}
          >
            Show setup checklist again
          </Button>
        )}
      </div>

      {setupResolved && !allDone && !onboardingDismissed && !onboardingOffForWorkspace && (
        <Card>
          <CardHeader>
            <div className="flex items-start justify-between gap-2">
              <div>
                {/* CardTitle renders a div, so each card title on this
                    page is spelled out as an h2 with the classes CardTitle applies;
                    card-title-classes.test.ts keeps the copies in step with the
                    primitive. Focus must stay on this one (it is what announces the card
                    is back), but the heading is not keyboard reachable, so the default
                    ring only reads as a full-width input. Ring off, focus on. */}
                <h2 tabIndex={-1} ref={restoreHeading} className="font-semibold leading-none tracking-tight outline-none">Get set up</h2>
                <CardDescription>
                  Finish these steps to get the most out of your workspace.
                </CardDescription>
              </div>
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 shrink-0"
                aria-label="Dismiss onboarding"
                disabled={!identity}
                onClick={() => {
                  if (workspace) onboardingStore.dismiss(workspace.id, identity?.id);
                  force();
                }}
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
          </CardHeader>
          <CardContent className="divide-y">
            {steps.map((s) => (
              <Step key={s.title} {...s} />
            ))}
          </CardContent>
        </Card>
      )}
      <WorkspaceSearch />

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {canReadMembers?.can !== false && (
        <Card>
          <CardHeader>
            <h2 className="font-semibold leading-none tracking-tight">Members</h2>
            <CardDescription>Manage workspace members and their roles</CardDescription>
          </CardHeader>
          <CardContent>
            <Link to="/members">
              <Button variant="outline">View Members</Button>
            </Link>
          </CardContent>
        </Card>
        )}

        {canReadInbox?.can !== false && (
        <Card>
          <CardHeader>
            <h2 className="font-semibold leading-none tracking-tight">Inbox</h2>
            <CardDescription>View your notifications and updates</CardDescription>
          </CardHeader>
          <CardContent>
            <Link to="/inbox">
              <Button variant="outline">Open Inbox</Button>
            </Link>
          </CardContent>
        </Card>
        )}
      </div>
    </div>
  );
}
