import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const appSource = readFileSync(new URL("./App.tsx", import.meta.url), "utf8");
const permissionSource = readFileSync(
  new URL("./providers/accessControlProvider.ts", import.meta.url),
  "utf8",
);

// CONV-AUTH-04: routes outside the authenticated layout are exactly the
// documented public set.
test("only documented public routes sit outside the authenticated layout", () => {
  // Relies on prettier output: the closing tag has the opening tag's indentation.
  const layout = appSource.match(/^( *)<Route\s+path="\/"[\s\S]*?^\1<\/Route>/m)?.[0];
  assert.ok(layout && layout.includes('<Authenticated key="app"'), "authenticated layout route not found");
  const outside = new Set<string>();
  for (const m of appSource.replace(layout, "").matchAll(/path="([^"]*)"/g)) {
    outside.add(m[1]);
  }
  outside.delete("*");
  const expected = new Set([
    "/login",
    "/register",
    "/forgot-password",
    "/reset-password",
    "/invitations/accept",
    "/oauth/callback",
    "/verify-email",
  ]);
  for (const p of expected) {
    assert.ok(outside.has(p), `public route ${p} is missing`);
  }
  for (const p of outside) {
    assert.ok(expected.has(p), `route ${p} sits outside the authenticated layout`);
  }
});

// CONV-AUTH-05: every resource has a permission-map entry except the four
// documented exceptions (notifications is key-only; admin-* are gated by
// AdminLayout for superusers).
test("every resource has a permission-map entry except documented exceptions", () => {
  const resources = new Set<string>();
  for (const m of appSource.matchAll(/name:\s*"([^"]+)"/g)) {
    resources.add(m[1]);
  }
  // Drop projectResources spread placeholder if captured (it is not a literal).
  const builtIn = new Set<string>();
  const mapBlock = permissionSource.slice(
    permissionSource.indexOf("BUILT_IN_PERMISSION_MAP"),
  );
  for (const m of mapBlock.matchAll(/^\s{2}("?)([a-z0-9-]+)\1:\s*\{/gm)) {
    builtIn.add(m[2]);
  }
  const exceptions: Record<string, string> = {
    notifications: "key-only scopes, backend enforces per-key permissions",
    "admin-users": "AdminLayout blocks non-superusers",
    "admin-workspaces": "AdminLayout blocks non-superusers",
    "admin-audit": "AdminLayout blocks non-superusers",
  };
  for (const name of resources) {
    if (name in exceptions) continue;
    assert.ok(
      builtIn.has(name),
      `resource ${name} has no permission-map entry`,
    );
  }
  for (const name of Object.keys(exceptions)) {
    assert.ok(resources.has(name), `exception resource ${name} is missing`);
  }
});

// CONV-FE-01: every resource declaring a create action has a matching route.
test("every create action has a matching create route", () => {
  const withCreate = new Set<string>();
  // One chunk per resource, so a nested object before `create` does not hide it.
  for (const chunk of appSource.split(/(?=\bname:\s*")/)) {
    const name = chunk.match(/^name:\s*"([^"]+)"/)?.[1];
    const create = chunk.match(/\bcreate:\s*"([^"]+)"/)?.[1];
    if (!name || !create) continue;
    withCreate.add(name);
    assert.ok(
      appSource.includes(`path="${create.replace(/^\//, "")}"`),
      `resource ${name} declares create ${create} with no matching route`,
    );
  }
  const expected = new Set(["workspaces", "api-keys", "webhooks"]);
  for (const name of expected) {
    assert.ok(withCreate.has(name), `expected create resource ${name} is missing`);
  }
});
