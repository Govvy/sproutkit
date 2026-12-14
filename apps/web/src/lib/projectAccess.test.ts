import assert from "node:assert/strict";
import { test } from "node:test";

import {
  normalizeProjectAccess,
  partitionProjectRoutes,
  projectMenuItemVisible,
  toAbsolutePath,
} from "./projectAccess.ts";

test("normalizeProjectAccess passes the three declared values through (AC-8)", () => {
  assert.equal(normalizeProjectAccess("workspace"), "workspace");
  assert.equal(normalizeProjectAccess("user"), "user");
  assert.equal(normalizeProjectAccess("public"), "public");
});

test("normalizeProjectAccess fails closed to workspace for absent/invalid values (AC-8)", () => {
  for (const value of [undefined, null, "", "User", "USER", "none", "private", 42, true, {}, []]) {
    assert.equal(normalizeProjectAccess(value), "workspace", JSON.stringify(value));
  }
});

test("partitionProjectRoutes buckets by normalized access, invalid/absent to workspace (AC-8)", () => {
  const routes = [
    { path: "a" },
    { path: "b", access: "user" },
    { path: "c", access: "public" },
    { path: "d", access: "bogus" },
    { path: "/e", access: "workspace" },
    { path: "f", access: 42 },
  ];
  const buckets = partitionProjectRoutes(routes);
  assert.deepEqual(buckets.workspace.map((r) => r.path), ["a", "d", "/e", "f"]);
  assert.deepEqual(buckets.user.map((r) => r.path), ["b"]);
  assert.deepEqual(buckets.public.map((r) => r.path), ["c"]);
});

test("partitionProjectRoutes accepts entries with no access field (existing adopter shape, PC-6)", () => {
  const buckets = partitionProjectRoutes([{ path: "project-demo" }]);
  assert.deepEqual(buckets.workspace.map((r) => r.path), ["project-demo"]);
  assert.deepEqual(buckets.user, []);
  assert.deepEqual(buckets.public, []);
});

test("toAbsolutePath strips leading slashes and prepends one (PC-6)", () => {
  assert.equal(toAbsolutePath("project-demo-public"), "/project-demo-public");
  assert.equal(toAbsolutePath("/project-demo-public"), "/project-demo-public");
  assert.equal(toAbsolutePath("//project-demo-public"), "/project-demo-public");
  assert.equal(toAbsolutePath(""), "/");
});

test("menu predicate: workspace/absent/invalid access keeps today's named-permission rule (AC-11/AC-12)", () => {
  const ctx = (permissions: string[]) => ({ hasWorkspace: true, permissions });
  for (const access of [undefined, "workspace", "bogus"]) {
    assert.equal(projectMenuItemVisible({ access, permission: null }, ctx([])), true);
    assert.equal(projectMenuItemVisible({ access, permission: "member:read" }, ctx(["member:read"])), true);
    assert.equal(projectMenuItemVisible({ access, permission: "member:read" }, ctx(["*"])), true);
    assert.equal(projectMenuItemVisible({ access, permission: "member:read" }, ctx([])), false);
    assert.equal(projectMenuItemVisible({ access, permission: "member:read" }, ctx(["inbox:read"])), false);
  }
});

test("menu predicate: workspace-kind item stays hidden with no workspace, permission or not (AC-11)", () => {
  const ctx = { hasWorkspace: false, permissions: [] };
  assert.equal(projectMenuItemVisible({ permission: "member:read" }, ctx), false);
  assert.equal(projectMenuItemVisible({ access: "workspace", permission: "member:read" }, ctx), false);
  assert.equal(projectMenuItemVisible({ access: "bogus", permission: "member:read" }, ctx), false);
  assert.equal(projectMenuItemVisible({ permission: null }, ctx), false);
  assert.equal(projectMenuItemVisible({ access: "workspace", permission: null }, ctx), false);
  assert.equal(projectMenuItemVisible({ access: "bogus", permission: null }, ctx), false);
});

test("menu predicate: user/public items pass with no workspace regardless of named permission (AC-11/AC-13)", () => {
  const ctx = { hasWorkspace: false, permissions: [] };
  for (const access of ["user", "public"]) {
    assert.equal(projectMenuItemVisible({ access, permission: null }, ctx), true);
    assert.equal(projectMenuItemVisible({ access, permission: "member:read" }, ctx), true);
  }
});

test("menu predicate: user/public items with a workspace follow the named-permission rule (AC-12)", () => {
  for (const access of ["user", "public"]) {
    assert.equal(
      projectMenuItemVisible({ access, permission: "member:read" }, { hasWorkspace: true, permissions: [] }),
      false,
    );
    assert.equal(
      projectMenuItemVisible({ access, permission: "member:read" }, { hasWorkspace: true, permissions: ["member:read"] }),
      true,
    );
    assert.equal(
      projectMenuItemVisible({ access, permission: "member:read" }, { hasWorkspace: true, permissions: ["*"] }),
      true,
    );
    assert.equal(
      projectMenuItemVisible({ access, permission: null }, { hasWorkspace: true, permissions: [] }),
      true,
    );
  }
});
