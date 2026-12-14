# Checklist: Connected accounts card and identity cleanup (#1871)

- [x] CHK001 Is every spec AC measurable (observable behaviour, named state, named outcome)? Yes — AC-1..AC-15 each state a given/when/then over the rendered page, requests, redirects, or test results.
- [x] CHK002 Does every FR map to at least one AC? Yes — FR-001..FR-014 are each cited by at least one AC in the spec.
- [x] CHK003 Does every AC have an implementing task and a test task? Yes — tasks.md phases 1–2 trace each AC; the test plan in plan.md names the test for every AC.
- [x] CHK004 Does every task trace to an AC or a polish purpose? Yes — T001..T016 each carry AC tags or the polish purpose; no task lacks one.
- [x] CHK005 Is there scope creep (tasks or files no AC needs)? No — App.tsx, the settings registry, authProvider, accessControlProvider, migrations, and settings are explicitly excluded; T016 guards the diff.
- [x] CHK006 Are all files and functions named in the plan confirmed to exist? Yes — every path was checked with ls/grep on the `c3ad3560` base (routes, callback page, sections, e2e harness, test helpers, i18n catalogue, Makefile targets); the one unverified mechanism (simple-rest header forwarding) is a stated builder check with a decided fallback.
- [x] CHK007 Are there unresolved clarification markers or invented requirements? No — the spec is Clarified with all answers recorded; the single judgement call (link-failure destination) is a non-blocking question on the spec comment with the plan proceeding on the suggested answer.
- [x] CHK008 Is there a smoke test (smallest real run)? Yes — targeted Playwright run of the new spec plus the existing callback spec (dev server on port 5317), and the backend linking test module.
- [x] CHK009 Is the quality gate named with its source? Yes — Makefile targets (`api-lint`, `api-test`, `web-build`, `web-test`, `web-test-e2e`) from the repo root Makefile and the area files' checks.
- [x] CHK010 Is rollback described and safe? Yes — single PR revert, no migrations or data changes, mutually dependent frontend/backend pieces revert together.
- [x] CHK011 Does the plan follow repo conventions (CONV-FE-04/05/06/07/08, CONV-AUTH-04/05/06, CONV-API-03/04) and area files? Yes — each is addressed in the plan header or approach; the single CONV-FE-05 exception is justified with an existing call-site precedent and a verification step.
- [x] CHK012 Are the high-risk seams (session teardown on the linked exchange, callback latch, redirect destination scope) called out with mitigations? Yes — Risks 1, 2, and 4 in plan.md, each with a covering test.
- [x] CHK013 Is AC-15 (account deletion) handled honestly? Yes — verification-only task T004 runs the dependency's existing database tests; new code only if they fail on the build base.
- [x] CHK014 Is the member-editor exclusion (AC-12) structural rather than incidental? Yes — the card mounts only in the own-profile section; the member-editor file is untouched.
