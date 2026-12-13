# Checklist: #1978

- [x] CHK001 Is every AC (AC-1 to AC-10) testable by a command or a file read named in the plan?
- [x] CHK002 Does every FR map to at least one AC and one task?
- [x] CHK003 Is the single tag list defined with a format and an owner file (AC-5)?
- [x] CHK004 Is the behaviour for an empty list and an unresolvable tag defined (AC-6)?
- [x] CHK005 Is cleanup defined for success and failure paths (AC-7)?
- [x] CHK006 Is the derived-repository gate defined and consistent with the `template-paths` precedent (AC-10)?
- [x] CHK007 Does the plan avoid duplicating the existing `db-check` job (it runs `make db-check` once per job, and `alembic check` per tag against the upgraded database)?
- [x] CHK008 Is each file named in the plan confirmed to exist or marked new?
- [x] CHK009 Does the plan change no migration, no `make api-migrate` and no `make db-check` (spec Out of Scope)?
- [x] CHK010 Are the seeded tables confirmed present in every listed tag, and is the risk of a later drop stated?
- [x] CHK011 Is the quality gate sourced from `AGENTS.md`, `Makefile` and `ci.yml`?
