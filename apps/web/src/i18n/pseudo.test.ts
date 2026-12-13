import assert from "node:assert/strict";
import { test } from "node:test";

import { pseudoCatalog, pseudoLocalize } from "./pseudo.ts";

test("pseudo text is accented, bracketed and longer than the source", () => {
  const out = pseudoLocalize("Page not found");
  assert.match(out, /^\[Þáĝé ñöţ ƒöûñð~+\]$/);
  assert.ok(out.length >= "Page not found".length * 1.3);
  assert.doesNotMatch(out.slice(1, -1).replace(/~/g, ""), /[A-Za-z]{2}/);
});

test("interpolations, nesting and component tags are kept intact", () => {
  const out = pseudoLocalize('Hi {{name}}, {{n, number}} $t(common.x, {"a":1}) <0>docs</0><1/>');
  for (const kept of ["{{name}}", "{{n, number}}", '$t(common.x, {"a":1})', "<0>", "</0>", "<1/>"]) {
    assert.ok(out.includes(kept), kept);
  }
});

test("an empty string stays empty inside the brackets", () => {
  assert.equal(pseudoLocalize(""), "[]");
});

test("a nested catalog keeps its shape", () => {
  const out = pseudoCatalog({ a: { b: "Save" }, c: "Go" });
  assert.deepEqual(Object.keys(out), ["a", "c"]);
  assert.equal(typeof (out.a as Record<string, unknown>).b, "string");
  assert.notEqual((out.a as Record<string, string>).b, "Save");
});
