import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

import { detailMessage, errorMessage } from "./errorMessage.ts";

test("errorMessage renders the interceptor's message instead of [object Object]", () => {
  // 409 string detail: normalizeError copies the FastAPI detail onto message.
  assert.equal(
    errorMessage({ message: "You cannot disable your own account" }),
    "You cannot disable your own account",
  );
  // 400 object detail: normalizeError leaves axios's default message in place.
  assert.equal(
    errorMessage({
      message: "Request failed with status code 400",
      response: { data: { detail: { code: "2fa_required" } } },
    }),
    "Request failed with status code 400",
  );
  assert.equal(errorMessage(new Error("kaboom")), "kaboom");
  assert.equal(errorMessage("boom"), "boom");
  assert.equal(errorMessage({}), "Request failed");
  assert.equal(errorMessage(null), "Request failed");
  assert.equal(errorMessage(undefined), "Request failed");
});

test("detailMessage turns a 422 validation list into readable text, never JSON", () => {
  // The body FastAPI returns for POST /auth/register with a reserved-TLD email (#1781).
  const detail = [
    {
      type: "value_error",
      loc: ["body", "email"],
      msg: "value is not a valid email address: The part after the @-sign is a special-use or reserved name that cannot be used with email.",
      input: "ada@acme.test",
      ctx: { reason: "The part after the @-sign is a special-use or reserved name that cannot be used with email." },
    },
  ];
  const text = detailMessage(detail);
  assert.equal(
    text,
    "value is not a valid email address: The part after the @-sign is a special-use or reserved name that cannot be used with email.",
  );
  assert.doesNotMatch(text ?? "", /[[{]/, "raw JSON leaked into the message");
  assert.equal(
    detailMessage([
      { loc: ["body", "password"], msg: "String should have at least 8 characters" },
      { loc: ["body", "first_name"], msg: "Field required" },
    ]),
    "String should have at least 8 characters; Field required",
  );
});

test("detailMessage keeps strings, and yields null for objects, empties and nothing", () => {
  assert.equal(detailMessage("Email already registered"), "Email already registered");
  // Structured details (the 2FA challenge) are data for the caller, not text.
  assert.equal(detailMessage({ code: "2fa_required", challenge_token: "t" }), null);
  assert.equal(detailMessage(""), null);
  assert.equal(detailMessage([]), null);
  assert.equal(detailMessage(null), null);
  assert.equal(detailMessage(undefined), null);
});

const srcRoot = fileURLToPath(new URL("..", import.meta.url));

// Five call sites fall back to a literal (`?? "Export failed"`, `|| "Failed to delete workspace"`) rather than
// to `String(err)`, so the sweeps below do not cover them: components/WorkspaceExportCard.tsx:68 and
// pages/settings/workspace/sections/GeneralSection.tsx:139,179,203,480.
//
// The walk is line-based: a cast split over two lines is out of scope, as is a cast whose additional
// property is a nested object type (`{ message?: string; response?: { detail: string } }`), because a
// regex cannot balance braces.
const sweep = (message: string, pattern: RegExp): void => {
  const sourceFiles = readdirSync(srcRoot, { recursive: true, withFileTypes: true })
    // Test files carry the pattern as a literal, including this one.
    .filter((entry) => entry.isFile() && /\.tsx?$/.test(entry.name) && !/\.(test|spec)\.tsx?$/.test(entry.name))
    .map((entry) => join(entry.parentPath, entry.name));
  assert.ok(sourceFiles.length > 0, "sweep scanned no source files");
  const hits: string[] = [];
  for (const file of sourceFiles) {
    readFileSync(file, "utf8")
      .split("\n")
      .forEach((line, index) => {
        if (pattern.test(line)) {
          hits.push(`${file.slice(srcRoot.length)}:${index + 1}`);
        }
      });
  }
  assert.deepEqual(hits, [], message);
};


// The cast body is shared so both sweeps widen together: `[^}]*` covers the member separators this repo
// uses (`;`, `,`, `|`) and cannot cross a `}`. It would cross a line break; the line-based walk above is
// what keeps a cast split over two lines out of scope. `message` has to be the first member.
const cast = String.raw`\((\w+) as \{ message\?: string\b[^}]*\}\)\??\.message`;
const nullishSweep = new RegExp(String.raw`String\(` + cast + String.raw` \?\? \1\)`);
const orStringSweep = new RegExp(cast + String.raw` \|\| String\(\1\)`);

test("no call site renders String((err as { message?: string })?.message ?? err)", () => {
  // Both the optional-chain `?.message` and the plain `.message` casts
  // existed in the codebase; the operand (x) is pinned by the backreference.
  sweep("String(x?.message ?? x) renders [object Object]", nullishSweep);
});

test("no call site renders (err as { message?: string })?.message || String(err)", () => {
  sweep("x?.message || String(x) renders [object Object]", orStringSweep);
});

test("the || sweep regex matches the non-optional .message spelling", () => {
  assert.match("(err as { message?: string })?.message || String(err)", orStringSweep);
  assert.match("(err as { message?: string }).message || String(err)", orStringSweep);
});

test("the ?? sweep regex matches the non-optional .message spelling", () => {
  assert.match("String((err as { message?: string })?.message ?? err)", nullishSweep);
  assert.match("String((err as { message?: string }).message ?? err)", nullishSweep);
});

// Call-site casts may carry additional properties, e.g. `{ message?: string; code?: string }`.
test("both sweeps catch casts with additional properties", () => {
  assert.match("(err as { message?: string; code?: string }).message || String(err)", orStringSweep);
  assert.match("(err as { message?: string; code?: string })?.message || String(err)", orStringSweep);
  assert.match("String((err as { message?: string; code?: string }).message ?? err)", nullishSweep);
  assert.match("String((err as { message?: string; code?: string })?.message ?? err)", nullishSweep);
  // `;`, `,` and `|` all separate members of the cast type.
  assert.match("(err as { message?: string, code?: string }).message || String(err)", orStringSweep);
  assert.match("String((err as { message?: string | null })?.message ?? err)", nullishSweep);
  // `\b` keeps `string` from matching a longer identifier.
  assert.doesNotMatch("(err as { message?: stringify }).message || String(err)", orStringSweep);
  // The operand stays pinned by the backreference even with the widened cast type.
  assert.doesNotMatch(
    "(err as { message?: string; code?: string }).message || String(other)",
    orStringSweep,
  );
  assert.doesNotMatch(
    "String((err as { message?: string; code?: string }).message ?? other)",
    nullishSweep,
  );
});
