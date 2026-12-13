# Checklist: Project-owned paths for web e2e tests and adopter docs (#1966)

- [x] CHK001 Is AC-1 measurable? Yes: the self-test and the script run over a range with changes under both paths and one template-owned file.
- [x] CHK002 Is AC-2 measurable? Yes: the self-test exits non-zero when either path is reported; T001 shows it red before T003.
- [x] CHK003 Is AC-3 measurable? Yes: a temporary spec passes in `make web-test-e2e` with no config change (T008).
- [x] CHK004 Is AC-4 measurable? Yes: both README files exist and name the directory as project-owned.
- [x] CHK005 Is AC-5 measurable? Yes: grep for both paths in `docs/UPGRADING.md` and `docs/product/ADMISSION.md`.
- [x] CHK006 Is AC-6 measurable? Yes: T010 compares the three lists.
- [x] CHK007 Does every FR have a task? FR-001 T003, FR-002 T001/T003, FR-003 T001, FR-004 T002/T008, FR-005 T004/T005, FR-006 T006, FR-007 T007.
- [x] CHK008 Does every AC appear in a task? AC-1 T003/T009, AC-2 T001, AC-3 T002/T008, AC-4 T004/T005, AC-5 T006/T007, AC-6 T010/T011.
- [x] CHK009 Is the issue's `make web-e2e` resolved? Yes: the spec clarifies the command is `make web-test-e2e`.
- [x] CHK010 Are the edits to `docs/UPGRADING.md` and `TEMPLATE_PATHS` local single-line additions that merge independently of #1968? Yes.
