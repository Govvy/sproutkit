import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("index.html asks search engines not to index the app", () => {
  assert.match(read("../index.html"), /<meta name="robots" content="noindex, nofollow"\s*\/>/);
});

test("robots.txt disallows all crawling", () => {
  const robots = read("../public/robots.txt");
  assert.match(robots, /^User-agent: \*$/m);
  assert.match(robots, /^Disallow: \/$/m);
});
