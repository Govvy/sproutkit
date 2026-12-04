# Feature Specification: Fail CI when a setting has no environment-template entry

**Issue**: #1827  **Status**: Clarified  **Areas**: area:api-http

## User Scenarios and Testing

### User Story 1 - Contributor learns immediately that a new setting lacks template documentation (Priority: P1)

A contributor adds a new application setting and forgets to document it in the
environment template. The automated convention verification fails on their
change and names the undocumented setting, so they add the template line
before merging instead of shipping an operator-visible option with no
documentation.

**Independent test**: introduce a new setting without a matching template
entry and run the convention verification; observe the failure naming the
setting. Remove the setting again and observe the verification passing
silently.

**Acceptance scenarios**:
1. Given a new setting with no matching template entry, When the convention
   verification runs, Then it reports the missing setting name and exits
   non-zero.
2. Given every setting has a matching template entry, When the convention
   verification runs, Then it prints nothing and exits zero.

### User Story 2 - Operator finds every tunable documented in the environment template (Priority: P1)

An operator setting up a deployment reads the environment template to learn
what the application can be configured with. Two existing rate-limit tunables
(a per-source mail budget and its time window) are missing from the template,
so the operator cannot discover or set them. After the fix, both appear in
the template with an explanatory comment each, and the documented list of
known deviations no longer carries an exception for this rule.

**Independent test**: enumerate every defined setting and confirm each has a
template entry with a comment; confirm the known-deviations record lists no
exception for this rule.

**Acceptance scenarios**:
1. Given the two rate-limit tunables, When the operator inspects the
   environment template, Then each tunable has an entry with an explanatory
   comment, using active values because neither tunable is a secret.
2. Given the completed fix, When the known-deviations record is read, Then it
   contains no exception for this rule.

### User Story 3 - Secret values stay out of the committed template (Priority: P2)

A contributor documents a setting whose value is a secret. The template
carries the entry commented out with a placeholder instead of a real value,
and the verification still counts that entry as present, so secret hygiene
and the completeness check do not conflict.

**Independent test**: document a setting with a commented-out template entry
and run the verification; observe it passing.

**Acceptance scenarios**:
1. Given a setting whose only template entry is commented out, When the
   convention verification runs, Then it treats the setting as present and
   does not report it.

## Requirements

- **FR-001**: The verification MUST compare every defined application setting
  against the environment template and report the name of each setting with
  no entry.
- **FR-002**: The verification MUST exit non-zero when any setting is missing
  and MUST produce no output and exit zero when none is missing.
- **FR-003**: A commented-out template entry MUST count as present.
- **FR-004**: The two missing rate-limit tunables MUST each gain a template
  entry with an explanatory comment, using active values.
- **FR-005**: The known-deviations record MUST carry no exception for this
  rule after the fix.
- **FR-006**: The verification MUST run as part of the standard and CI
  verification so that pull requests exercise it.

## Acceptance Criteria

- **AC-1**: On the finished branch the verification prints nothing and exits
  zero (covers FR-002, FR-005 in effect).
- **AC-2**: Adding a setting without a template entry makes the verification
  print the missing name and exit non-zero (covers FR-001, FR-002).
- **AC-3**: A commented-out entry for a setting makes the verification treat
  that setting as present (covers FR-003).
- **AC-4**: Both rate-limit tunables appear in the template, each with an
  explanatory comment and an active (uncommented) value (covers FR-004).
- **AC-5**: The known-deviations record contains no row for this rule
  (covers FR-005).
- **AC-6**: The verification is wired into the standard and CI verification
  path, so a pull request adding an undocumented setting fails before merge
  (covers FR-006).

## Edge Cases

- Setting names containing digits or multiple underscores map to their
  uppercase template form without false reports.
- Indented lines that declare no setting (validators, methods, nested
  configuration blocks) do not produce spurious missing reports.
- Template entries with leading whitespace before the comment marker still
  count as present.
- A setting removed from the application while its template entry remains
  causes no failure (the check is one-directional).

## Out of Scope

- Runtime behaviour and default values of any setting; nothing the
  application does at startup or request time changes.
- Validation of template values or of comment wording beyond presence of an
  entry with a comment.
- Checks for any other convention rule.
- An allowlist or exception mechanism for missing entries; the two-line fix
  costs less than the mechanism.

## Clarifications

- Q: Are either of the two missing tunables secrets that must be committed
  only as commented-out placeholders? -> A: No. Both are plain integer
  rate-limit budgets with non-secret defaults, documented alongside
  neighbouring plain-value entries. Their template lines use active values
  (chosen by agent from the settings definition and surrounding template
  style).
- Q: Should the check extend the planned conventions script or stand alone
  beside the existing check scripts? -> A: Either satisfies this spec; the
  plan stage chooses following the repository's existing check-script
  pattern. The spec constrains only the observable behaviour (chosen by
  agent per the issue's stated latitude).
