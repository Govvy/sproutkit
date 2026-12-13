/**
 * Project-owned workspace settings tabs. A registered section is listed in the
 * workspace settings nav and routed at `/settings/workspace/<key>` with no edit
 * to `App.tsx`.
 *
 * ```ts
 * import { workspaceSettings } from "@/pages/settings/workspace/registry";
 *
 * workspaceSettings.register({
 *   key: "billing",
 *   label: "Billing",
 *   component: BillingSection,
 *   permission: "billing:read",
 *   order: 60,
 * });
 * ```
 */
export {};
