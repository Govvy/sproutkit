# Project-owned web e2e tests

This directory is project-owned. Template releases never change it, and
`scripts/check-template-paths.sh` does not report files here.

Put your own `*.spec.ts` files in this directory. They run with the template
specs in `make web-test-e2e`; no Playwright config change is needed.
