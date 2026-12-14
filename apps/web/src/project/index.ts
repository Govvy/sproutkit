import { createElement } from "react";
import type { ReactNode } from "react";
import { FileText } from "lucide-react";
import type { MenuItem } from "../components/AppLayout";
import type { ProjectAccess } from "../lib/projectAccess";
import { DemoPage, DemoPublicPage, DemoUserPage } from "./DemoPage";
import "./workspaceSettings";

/**
 * Project-owned extension seams. A derived project adds a page by editing
 * only this package: append a resource, a route, a menu item, and a
 * permission-map entry here (entity types live in `./types.ts`). The three
 * template-owned integration points (`App.tsx`, `AppLayout.tsx`,
 * `accessControlProvider.ts`) spread these exports in through one-time edits
 * and never change per page afterwards. `./workspaceSettings` registers
 * workspace settings tabs as a side effect of this import.
 *
 * Guard designation (`access`, optional on routes and menu items): omit it
 * or set `"workspace"` for today's behaviour — a signed-in user holding no
 * workspace is redirected home. Set `"user"` for a signed-in-only page that
 * needs no workspace, or `"public"` for a page reachable with no session,
 * rendered outside the signed-in frame. An unrecognised value is treated as
 * `"workspace"`. Route paths are relative to the `/` layout (`"my-page"`);
 * public routes are rendered at their absolute path (`"/my-page"`). A menu
 * item's access decides who sees the entry, independently of its page's
 * route access: with a workspace, the item's named permission still decides
 * visibility for `"user"`/`"public"` items. The demo entries below are seed
 * examples: replace or remove them when building a real project.
 */
export const projectResources = [
  { name: "project-demo", list: "/project-demo", meta: { label: "Project Demo" } },
];

export type ProjectRoute = { path: string; element: ReactNode; access?: ProjectAccess };

export const projectRoutes: ProjectRoute[] = [
  { path: "project-demo", element: createElement(DemoPage) },
  { path: "project-demo-user", element: createElement(DemoUserPage), access: "user" },
  { path: "project-demo-public", element: createElement(DemoPublicPage), access: "public" },
];

export const projectMenuItems: MenuItem[] = [
  { id: "project-demo", to: "/project-demo", label: "Project Demo", icon: FileText, permission: "member:update" },
  { id: "project-demo-user", to: "/project-demo-user", label: "Project Demo (user)", icon: FileText, permission: "member:read", access: "user" },
  { id: "project-demo-public", to: "/project-demo-public", label: "Project Demo (public)", icon: FileText, permission: null, access: "public" },
];

/**
 * Demo gates on `member:update`: an existing server-side permission held by
 * owner/admin roles but not by editor/viewer roles, so both gating directions
 * are provable with the seeded users (`admin@example.com` vs
 * `user1@example.com` in the same workspace).
 */
export const projectPermissionMap: Record<string, Record<string, string>> = {
  "project-demo": {
    list: "member:update",
  },
};
