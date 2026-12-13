import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { createSettingsRegistry, isSectionDenied, settingsRoutes } from "../types.ts";

const Stub = () => null;
const Custom = () => null;
const BUILT_IN = ["general", "roles", "jobs", "users", "audit"];

const builtIn = () =>
  createSettingsRegistry(
    BUILT_IN.map((key, i) => ({ key, label: key, component: Stub, order: (i + 1) * 10 })),
  );

test("a registered section is listed and routed by key with its own component", () => {
  const registry = createSettingsRegistry([{ key: "general", label: "General", component: Stub, order: 10 }]);
  registry.register({ key: "billing", label: "Billing", component: Custom, order: 60 });

  assert.ok(registry.getVisible(() => true).some((s) => s.key === "billing"));
  const route = settingsRoutes(registry.sections).find((r) => r.path === "billing");
  assert.equal(route?.component, Custom);
});

test("a registered section with a missing permission is hidden and denied", () => {
  const registry = builtIn();
  registry.register({ key: "billing", label: "Billing", component: Custom, permission: "billing:read" });
  const can = (p?: string) => !p || p !== "billing:read";
  const billing = registry.getByKey("billing");

  assert.ok(!registry.getVisible(can).some((s) => s.key === "billing"));
  assert.equal(isSectionDenied(billing, can), true);
  assert.equal(isSectionDenied(registry.getByKey("general"), can), false);
});

test("an unknown key is not denied here (the catch-all route handles it)", () => {
  assert.equal(isSectionDenied(undefined, () => false), false);
});

test("a hidden section stays routable", () => {
  const registry = builtIn();
  registry.register({ key: "hidden", label: "Hidden", component: Custom, visible: false });

  assert.ok(settingsRoutes(registry.sections).some((r) => r.path === "hidden"));
  assert.equal(isSectionDenied(registry.getByKey("hidden"), () => true), false);
});

test("the built-in workspace registry keys keep their URLs", () => {
  const src = readFileSync(new URL("./registry.ts", import.meta.url), "utf8");
  const keys = [...src.matchAll(/^\s+key: "([^"]+)"/gm)].map((m) => m[1]);
  assert.deepEqual(keys, BUILT_IN);
});

test("the registry and project index sources name the project registration file", () => {
  const registry = readFileSync(new URL("./registry.ts", import.meta.url), "utf8");
  const index = readFileSync(new URL("../../../project/index.ts", import.meta.url), "utf8");
  assert.match(registry, /project\/workspaceSettings\.ts/);
  assert.match(index, /import "\.\/workspaceSettings"/);
});
