import assert from "node:assert/strict";
import { test } from "node:test";

import type { Identity } from "@/types";

import { passwordlessFromIdentity, setPasswordValid } from "./set-password.ts";

const identity = (password_set?: boolean): Identity =>
  ({
    id: "user-1",
    email: "e2e@example.com",
    display_name: "E2E User",
    workspaces: [],
    permissions: [],
    password_set,
  }) as Identity;

test("passwordlessFromIdentity is true only for an explicit false", () => {
  assert.equal(passwordlessFromIdentity(identity(false)), true);
  assert.equal(passwordlessFromIdentity(identity(true)), false);
  assert.equal(passwordlessFromIdentity(identity(undefined)), false);
  assert.equal(passwordlessFromIdentity(null), false);
  assert.equal(passwordlessFromIdentity(undefined), false);
});

test("setPasswordValid requires the existing policy, a match, and the code when enabled", () => {
  // Short (either field) never validates; matching alone is not enough.
  assert.equal(setPasswordValid("Short1!", "Short1!", "", false), false);
  assert.equal(setPasswordValid("LongEnough1!", "Short1!", "", false), false);
  // Mismatch blocks.
  assert.equal(setPasswordValid("Newpass123!", "Otherpass1!", "", false), false);
  // Match at policy length validates without a code when 2FA is off.
  assert.equal(setPasswordValid("Newpass123!", "Newpass123!", "", false), true);
  // Over the 72-char server bound never validates (matching pair included);
  // exactly 72 still does.
  assert.equal(setPasswordValid("x".repeat(73), "x".repeat(73), "", false), false);
  assert.equal(setPasswordValid("x".repeat(72), "x".repeat(72), "", false), true);
  // With 2FA on, a 6+ char code is required as well.
  assert.equal(setPasswordValid("Newpass123!", "Newpass123!", "", true), false);
  assert.equal(setPasswordValid("Newpass123!", "Newpass123!", "12345", true), false);
  assert.equal(setPasswordValid("Newpass123!", "Newpass123!", "123456", true), true);
});
