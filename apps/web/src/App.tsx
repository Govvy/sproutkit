import { useEffect, useState } from "react";

import { Refine, Authenticated } from "@refinedev/core";
import routerProvider from "@refinedev/react-router";
import {
  BrowserRouter,
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router";
import { toast } from "sonner";

import { useNotificationProvider } from "./components/refine-ui/notification/use-notification-provider";
import { Toaster } from "./components/refine-ui/notification/toaster";
import { ThemeProvider } from "./components/refine-ui/theme/theme-provider";
import { dataProvider } from "./providers/dataProvider";
import { authProvider } from "./providers/authProvider";
import { liveProvider } from "./providers/liveProvider";
import { accessControlProvider } from "./providers/accessControlProvider";
import { queryClient } from "./providers/queryClient";
import { WorkspaceProvider, useWorkspace } from "./contexts/WorkspaceContext";
import { LocaleSync } from "./i18n/LocaleSync";
import { AppLayout } from "./components/AppLayout";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { OAuthCallbackPage } from "./components/AuthConfig";
import { ForgotPasswordPage } from "./pages/ForgotPasswordPage";
import { ResetPasswordPage } from "./pages/ResetPasswordPage";
import { VerifyEmailPage } from "./pages/VerifyEmailPage";
import { DashboardPage } from "./pages/DashboardPage";
import { AdminIndex, AdminLayout } from "./pages/admin/sections/AdminLayout";
import { UsersSection as AdminUsersSection } from "./pages/admin/sections/UsersSection";
import { WorkspacesSection as AdminWorkspacesSection } from "./pages/admin/sections/WorkspacesSection";
import { AuditSection as AdminAuditSection } from "./pages/admin/sections/AuditSection";
import { WorkspaceCreatePage } from "./pages/WorkspaceCreatePage";
import { MembersPage } from "./pages/MembersPage";
import { ReceivedInvitationsPage } from "./pages/ReceivedInvitationsPage";
import { InvitationAcceptPage } from "./pages/InvitationAcceptPage";
import { ApiKeyCreatePage } from "./pages/ApiKeyCreatePage";
import { ApiKeysPage } from "./pages/ApiKeysPage";
import { WebhookCreatePage } from "./pages/WebhookCreatePage";
import { WebhooksPage } from "./pages/WebhooksPage";
import { InboxPage } from "./pages/InboxPage";
import { JobDetailPage } from "./pages/JobDetailPage";
import { JobRunPage } from "./pages/JobRunPage";
import { ProfileSettingsLayout } from "./pages/settings/profile/ProfileSettingsLayout";
import { GeneralSection as ProfileGeneralSection } from "./pages/settings/profile/sections/GeneralSection";
import { NotificationsSection as ProfileNotificationsSection } from "./pages/settings/profile/sections/NotificationsSection";
import { SecuritySection } from "./pages/settings/profile/sections/SecuritySection";
import { WorkspacesSection } from "./pages/settings/profile/sections/WorkspacesSection";
import { UserSettingsLayout } from "./pages/settings/user/UserSettingsLayout";
import { userSettings } from "./pages/settings/user/registry";
import { NotFoundPage } from "./pages/NotFoundPage";
import { WorkspaceSettingsLayout } from "./pages/settings/workspace/WorkspaceSettingsLayout";
import { workspaceSettings } from "./pages/settings/workspace/registry";
import { settingsRoutes } from "./pages/settings/types";
import { returnToStore } from "./utils/storage";
import { projectResources, projectRoutes } from "./project";
import { partitionProjectRoutes, toAbsolutePath } from "./lib/projectAccess";
import { resolveHomeRoute, type HomeRouteDecision } from "./lib/postAuthLanding";
import { projectLandingPath } from "./project/landing";

/**
 * Where the guard sends a signed-out visitor. The destination they asked for is
 * recorded so sign-in can return them to it.
 *
 * This is the `/` group's `Authenticated` fallback, so it only ever runs for a
 * guarded route — never on /login, /register or /invitations/accept, which
 * would record the sign-in page as its own destination. Written on mount, not
 * on every location change: <Navigate> replaces this render immediately, and
 * only the location at the moment of denial is the destination.
 */
function ToLogin() {
  const { pathname, search, hash } = useLocation();
  useEffect(() => {
    returnToStore.set(pathname + search + hash);
  }, []);
  return <Navigate to="/login" replace />;
}

// A splat route resolves a relative `to` against the matched splat, so an unknown
// member-editor tab would grow the URL on every hop. Match the two sibling
// settings layouts: redirect to an absolute path.
function MemberSettingsFallback() {
  const { id = "" } = useParams();
  return <Navigate to={`/users/${id}/settings/general`} replace />;
}

/**
 * With zero workspaces nothing auto-selects, so useWorkspaceQuery keeps every
 * workspace-scoped query disabled: the page hangs on `isPending` or renders a
 * misleading empty list. DashboardPage already carries the "No workspace yet"
 * card and the create CTA, so send them there. This lives in the router rather
 * than in WorkspaceProvider because the provider also wraps the workspace-free
 * routes (settings/profile, users/:id/settings, workspaces/create, admin,
 * invitations).
 *
 * WorkspaceProvider renders nothing until the identity settles, so `workspaces`
 * is empty only once the identity is known to hold none: the guard never fires
 * on an identity that is still loading.
 */
function RequireWorkspace() {
  const { workspaces } = useWorkspace();
  const hasNoWorkspace = workspaces.length === 0;
  useEffect(() => {
    // The redirect moves the user without changing the page, and the dashboard's
    // "No workspace yet" card only explains it visually. sonner's <Toaster> is
    // the page's aria-live region, so this is what announces the move.
    if (hasNoWorkspace) {
      toast("You need a workspace to open that page. Showing your dashboard instead.", {
        // sonner auto-increments an id per call and dedups only on a supplied
        // one, so StrictMode's double-invoked mount effect needs this to land
        // one announcement instead of two.
        id: "workspace-guard-redirect",
      });
    }
  }, [hasNoWorkspace]);
  if (hasNoWorkspace) return <Navigate to="/" replace />;
  return <Outlet />;
}

/**
 * The `/` index route. A user with no workspace always gets the dashboard
 * (and its no-workspace guidance), so the guard's redirect to `/` terminates
 * here. Otherwise the project landing hook decides: a usable path redirects
 * there, anything else shows the dashboard. While the hook resolves the
 * dashboard renders, so there is no blank screen.
 */
function HomeRoute() {
  const { workspaces } = useWorkspace();
  const [decision, setDecision] = useState<HomeRouteDecision | null>(null);
  const workspaceCount = workspaces.length;
  useEffect(() => {
    let cancelled = false;
    void resolveHomeRoute({ workspaceCount, hook: projectLandingPath }).then((next) => {
      if (!cancelled) setDecision(next);
    });
    return () => {
      cancelled = true;
    };
  }, [workspaceCount]);
  if (workspaceCount === 0) return <DashboardPage />;
  if (decision?.type === "navigate") return <Navigate to={decision.to} replace />;
  return <DashboardPage />;
}

export function App() {
  // Project routes choose their guard by access (default "workspace"):
  // see lib/projectAccess.ts. Each bucket maps to one existing guard group
  // below; invalid/absent access lands in the workspace bucket (fail-closed).
  const projectRouteBuckets = partitionProjectRoutes(projectRoutes);
  return (
    <ThemeProvider>
      <BrowserRouter>
      <Refine
        dataProvider={dataProvider}
        authProvider={authProvider}
        liveProvider={liveProvider}
        accessControlProvider={accessControlProvider}
        routerProvider={routerProvider}
        notificationProvider={useNotificationProvider()}
        options={{
          syncWithLocation: true,
          liveMode: "auto",
          reactQuery: {
            clientConfig: queryClient,
          },
        }}
        resources={[
          { name: "workspaces", list: "/", create: "/workspaces/create" },
          { name: "members", list: "/members" },
          { name: "roles", list: "/settings/workspace/roles" },
          { name: "api-keys", list: "/api-keys", create: "/api-keys/create" },
          { name: "webhooks", list: "/webhooks", create: "/webhooks/create" },
          { name: "invitations", list: "/invitations" },
          { name: "notifications", list: "/inbox", meta: { label: "Inbox" } },
          { name: "conversations", list: "/inbox", meta: { hide: true } },
          { name: "messages", list: "/inbox", meta: { hide: true } },
          {
            name: "jobs",
            list: "/settings/workspace/jobs",
            show: "/jobs/:id",
            meta: { label: "Scheduled Jobs" },
          },
          { name: "audit", list: "/audit", meta: { hide: true } },
          // Member editor. Registered so useGo() can resolve the path; the tabs
          // themselves are the routes in the <Routes> block below.
          { name: "member-profiles", show: "/users/:id/settings", meta: { hide: true } },
          { name: "admin-users", list: "/admin/users", meta: { hide: true } },
          { name: "admin-workspaces", list: "/admin/workspaces", meta: { hide: true } },
          { name: "admin-audit", list: "/admin/audit", meta: { hide: true } },
          ...projectResources,
        ]}
      >
        <Routes>
          {/* Pathless layout: everything that needs the workspace context lives
              here. The four public auth routes below are top-level siblings —
              they read no workspace context, and wrapping /oauth/callback in the
              provider would unmount and remount it mid-exchange on every
              identity settle, because the gate renders nothing while the
              identity loads. */}
          <Route
            element={
              <WorkspaceProvider>
                <Outlet />
              </WorkspaceProvider>
            }
          >
            <Route
              path="/"
              element={
                <Authenticated key="app" fallback={<ToLogin />}>
                  <AppLayout>
                    <LocaleSync />
                    <Outlet />
                  </AppLayout>
                </Authenticated>
              }
            >
              <Route index element={<HomeRoute />} />
              <Route path="admin" element={<AdminLayout />}>
                <Route index element={<AdminIndex />} />
                <Route path="users" element={<AdminUsersSection />} />
                <Route path="workspaces" element={<AdminWorkspacesSection />} />
                <Route path="audit" element={<AdminAuditSection />} />
              </Route>
              <Route path="workspaces/create" element={<WorkspaceCreatePage />} />
              <Route path="invitations" element={<ReceivedInvitationsPage />} />
              {/* Every route below reads the active workspace; the guard keeps a
                  user in zero workspaces out instead of stranding them here.
                  Workspace-free routes (settings/profile, users/:id/settings,
                  workspaces/create, admin, invitations) stay outside — the guard
                  redirects on zero workspaces, and those pages are reachable
                  without one. See RequireWorkspace's doc comment above. */}
              <Route element={<RequireWorkspace />}>
                <Route path="members" element={<MembersPage />} />
                <Route path="api-keys/create" element={<ApiKeyCreatePage />} />
                <Route path="api-keys" element={<ApiKeysPage />} />
                <Route path="webhooks/create" element={<WebhookCreatePage />} />
                <Route path="webhooks" element={<WebhooksPage />} />
                <Route path="inbox" element={<InboxPage />} />
                {/* Jobs detail stays top-level; list moved into workspace settings */}
                <Route path="jobs/:id" element={<JobDetailPage />} />
                <Route path="jobs/:id/runs/:runId" element={<JobRunPage />} />
                <Route path="settings/workspace" element={<WorkspaceSettingsLayout />}>
                  <Route index element={<Navigate to="general" replace />} />
                  {settingsRoutes(workspaceSettings.sections).map((r) => (
                    <Route key={r.path} path={r.path} element={<r.component />} />
                  ))}
                  <Route
                    path="*"
                    element={<Navigate to="/settings/workspace/general" replace />}
                  />
                </Route>
                {/* Legacy redirects — keep old URLs working. Inside the guard for
                    the same reason as the routes above; their workspace-free
                    siblings are listed just outside it. See the comment on the
                    RequireWorkspace group above. */}
                <Route path="roles" element={<Navigate to="/settings/workspace/roles" replace />} />
                <Route path="jobs" element={<Navigate to="/settings/workspace/jobs" replace />} />
                {/* Project-owned pages with workspace access (the default):
                    everything here needs a workspace. "user"/"public"
                    project pages map to the groups below/outside instead. */}
                {projectRouteBuckets.workspace.map((r) => (
                  <Route key={r.path} path={r.path} element={r.element} />
                ))}
              </Route>
              {/* Project pages declared access: "user" — signed-in only.
                  Inside the authenticated layout (so a signed-out visitor
                  records a return-to) but outside RequireWorkspace, next to
                  the other workspace-free signed-in routes. */}
              {projectRouteBuckets.user.map((r) => (
                <Route key={r.path} path={r.path} element={r.element} />
              ))}
              <Route path="settings/profile" element={<ProfileSettingsLayout />}>
                <Route index element={<Navigate to="general" replace />} />
                <Route path="general" element={<ProfileGeneralSection />} />
                <Route path="notifications" element={<ProfileNotificationsSection />} />
                <Route path="security" element={<SecuritySection />} />
                <Route path="workspaces" element={<WorkspacesSection />} />
                <Route path="*" element={<Navigate to="/settings/profile/general" replace />} />
              </Route>
              {/* Member editor: same sections, target-aware. New tabs come from
                  `userSettings`; keep this map in sync with that registry. */}
              <Route path="users/:id/settings" element={<UserSettingsLayout />}>
                <Route index element={<Navigate to="general" replace />} />
                {userSettings.sections.map((s) => (
                  <Route key={s.key} path={s.key} element={<s.component />} />
                ))}
                <Route path="*" element={<MemberSettingsFallback />} />
              </Route>
              <Route path="*" element={<NotFoundPage />} />
            </Route>
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            {/* Emailed invite link — public: the recipient may not have an account yet. */}
            <Route
              path="/invitations/accept"
              element={
                <div className="bg-background flex min-h-screen items-center justify-center p-4">
                  <InvitationAcceptPage />
                </div>
              }
            />
            {/* Project pages declared access: "public" — no session needed.
                Inside WorkspaceProvider (which renders children signed out)
                but outside the authenticated layout, at absolute paths. */}
            {projectRouteBuckets.public.map((r) => (
              <Route key={r.path} path={toAbsolutePath(r.path)} element={r.element} />
            ))}
            {/* Unreachable guard: both splats score the same, so the "/" layout's nested
                path="*" (declared first) wins for any path no other route claims and
                renders NotFoundPage — moving this route above "/" would flip that.
                Authenticated's fallback sends a signed-out visitor to /login. */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
          <Route
            path="/login"
            element={
              <Authenticated key="login" fallback={<LoginPage />}>
                <Navigate to="/" replace />
              </Authenticated>
            }
          />
          <Route
            path="/register"
            element={
              <Authenticated key="register" fallback={<RegisterPage />}>
                <Navigate to="/" replace />
              </Authenticated>
            }
          />
          <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
        </Routes>
        <Toaster />
      </Refine>
      </BrowserRouter>
    </ThemeProvider>
  );
}
