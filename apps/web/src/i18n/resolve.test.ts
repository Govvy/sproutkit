import assert from "node:assert/strict";
import { test } from "node:test";

import { resolveLocale } from "./resolve.ts";

const SUPPORTED = ["en", "de", "en-XA"];

test("the saved user locale wins over everything else", () => {
  assert.equal(resolveLocale({ user: "de", workspace: "en-XA", browser: ["en"] }, SUPPORTED), "de");
});

test("the workspace default applies when the user has none", () => {
  assert.equal(resolveLocale({ user: null, workspace: "en-XA", browser: ["de"] }, SUPPORTED), "en-XA");
});

test("an unsupported saved locale falls through to the next step", () => {
  assert.equal(resolveLocale({ user: "fr", workspace: "xx", browser: ["de"] }, SUPPORTED), "de");
});

test("a browser tag matches exactly, then by base language, in preference order", () => {
  assert.equal(resolveLocale({ browser: ["fr-FR", "de-AT", "en"] }, SUPPORTED), "de");
  assert.equal(resolveLocale({ browser: ["en-XA"] }, SUPPORTED), "en-XA");
});

test("nothing usable resolves to en", () => {
  assert.equal(resolveLocale({ browser: ["fr", "ja-JP"] }, SUPPORTED), "en");
  assert.equal(resolveLocale({}, SUPPORTED), "en");
});
