import assert from "node:assert/strict";
import { test } from "node:test";

import { identityEmail, parseLinkOutcome, providerLabel } from "./connected-accounts.ts";

const providers = [
  { id: "google", display_name: "Google" },
  { id: "github", display_name: "GitHub" },
];

test("identityEmail trims a reported email and falls back to null", () => {
  assert.equal(identityEmail("  a@example.com "), "a@example.com");
  assert.equal(identityEmail("a@example.com"), "a@example.com");
  assert.equal(identityEmail(null), null);
  assert.equal(identityEmail(undefined), null);
  assert.equal(identityEmail(""), null);
  assert.equal(identityEmail("   "), null);
});

test("providerLabel uses the display name when configured, else the raw id", () => {
  assert.equal(providerLabel(providers, "google"), "Google");
  assert.equal(providerLabel(providers, "github"), "GitHub");
  assert.equal(providerLabel(providers, "deconfigured-idp"), "deconfigured-idp");
  assert.equal(providerLabel([], "google"), "google");
  assert.equal(providerLabel(providers, ""), "");
});

test("parseLinkOutcome reads a linked provider id", () => {
  assert.deepEqual(parseLinkOutcome("?linked=google"), { kind: "linked", provider: "google" });
  assert.deepEqual(parseLinkOutcome("linked=git%20hub"), { kind: "linked", provider: "git hub" });
});

test("parseLinkOutcome maps allowlisted link errors to specific kinds", () => {
  assert.deepEqual(
    parseLinkOutcome("?error=this%20sign-in%20is%20already%20linked%20to%20another%20account"),
    { kind: "error", error: "already_linked" },
  );
  assert.deepEqual(parseLinkOutcome("?error=invalid%20or%20expired%20link%20token"), {
    kind: "error",
    error: "invalid_token",
  });
});

test("parseLinkOutcome maps any other error value to generic, never verbatim", () => {
  assert.deepEqual(parseLinkOutcome("?error=sign-in%20failed"), {
    kind: "error",
    error: "generic",
  });
  assert.deepEqual(parseLinkOutcome("?error=some%20attacker%20text"), {
    kind: "error",
    error: "generic",
  });
  assert.deepEqual(parseLinkOutcome("?error="), { kind: "error", error: "generic" });
});

test("parseLinkOutcome prefers error over linked when both are present", () => {
  assert.deepEqual(parseLinkOutcome("?linked=google&error=sign-in%20failed"), {
    kind: "error",
    error: "generic",
  });
});

test("parseLinkOutcome is null without linked or error params", () => {
  assert.equal(parseLinkOutcome(""), null);
  assert.equal(parseLinkOutcome("?other=1"), null);
});
