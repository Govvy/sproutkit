#!/usr/bin/env python3
"""Merge queue: squash-merge approved PRs into the integration branch.

One scheduler run merges at most one PR; gate failures skip to the next
candidate. All decision logic lives here so it runs locally with --dry-run
and is unit testable; .github/workflows/merge-queue.yml only declares
triggers, concurrency, and the call to this script.

Standard library only. All gh/git subprocess calls go through
MergeQueue._run so --dry-run can prove zero mutations.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime

INTEGRATION_BRANCH = "dev"
MERGE_LABEL = "agent:merge"
P0_LABEL = "P0"
VALID_AREAS = ("api", "web", "db", "infra")

# Identity for the queue's own commits (reverts). A bot identity, never a
# person's: the runner has no git config, so `git commit` would fail with
# "fatal: empty ident name" without it.
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

AREA_RE = re.compile(r"^\s*(?:\*\*)?Area:(?:\*\*)?\s*(.+?)\s*$", re.MULTILINE)
NOTE_RE = re.compile(r"^\s*(?:\*\*)?Release-note:(?:\*\*)?\s*(.*?)\s*$", re.MULTILINE)
CLOSING_KEYWORD_RE = re.compile(r"\b(?:closes|fixes|resolves)\s*#(\d+)", re.IGNORECASE)

# Gate number -> follow-up label on failure. Gate 1 changes no mark (the
# next `ci` completion retries); gate 5 is advisory in Stage 1 (FR-007) so
# it carries a label only when approval is enforced (Stage 2).
GATE_LABELS = {
    2: "agent:revise",  # base is not the integration branch
    3: "agent:rebase",  # textual conflict
    4: "agent:ci-fix",  # PR checks red
    5: "agent:review",  # approval missing/stale (enforcing stage only)
    6: "agent:revise",  # Area line invalid
}
GATE_NAMES = {
    1: "dev CI green",
    2: "base is dev",
    3: "mergeable",
    4: "PR checks green",
    5: "approval at head",
    6: "trailers",
}


@dataclass
class Trailers:
    area: str | None
    note: str | None
    errors: list


def parse_trailers(body):
    """Extract and validate the Area:/Release-note: trailer lines."""
    body = body or ""
    areas = AREA_RE.findall(body)
    notes = NOTE_RE.findall(body)
    errors = []
    area = None
    note = None
    if len(areas) > 1:
        errors.append("multiple Area: lines")
    elif not areas or not areas[0].strip():
        errors.append("missing Area: line")
    elif areas[0].strip().lower() not in VALID_AREAS:
        errors.append("invalid Area: %r (want one of %s)" % (areas[0].strip(), "/".join(VALID_AREAS)))
    else:
        area = areas[0].strip().lower()
    if len(notes) > 1:
        errors.append("multiple Release-note: lines")
    elif not notes or not notes[0].strip():
        errors.append("missing Release-note: line")
    else:
        note = notes[0].strip()
    return Trailers(area=area, note=note, errors=errors)


def resolve_note(body, title):
    """Release-note value for the squash body.

    Scope rule: a missing line never blocks a merge; the PR title is used.
    """
    parsed = parse_trailers(body)
    if parsed.note:
        return parsed.note, False
    return (title or "").strip(), True


def select_candidate(prs):
    """Oldest P0 PR with agent:merge, else oldest agent:merge (FIFO)."""
    if not prs:
        return None
    key = lambda p: (p.get("merge_labeled_at") or "\U0010FFFF", p["number"])  # noqa: E731
    p0 = [p for p in prs if p.get("is_p0")]
    pool = p0 if p0 else list(prs)
    return sorted(pool, key=key)[0]


@dataclass
class GateResult:
    number: int
    status: str  # pass | fail | advisory
    detail: str


def evaluate_gates(dev_ci_ok, pr, enforce_approval=False):
    """Evaluate the six merge gates in fixed order (pure, testable)."""
    results = []
    results.append(
        GateResult(1, "pass" if dev_ci_ok else "fail",
                   "latest ci on dev is green" if dev_ci_ok else "dev CI not green")
    )
    results.append(
        GateResult(2, "pass" if pr.get("base_ok") else "fail",
                   "base is dev" if pr.get("base_ok") else "base is %r" % pr.get("base"))
    )
    results.append(
        GateResult(3, "pass" if pr.get("mergeable") else "fail",
                   "mergeable" if pr.get("mergeable") else "textual conflict")
    )
    results.append(
        GateResult(4, "pass" if pr.get("checks_ok") else "fail",
                   "checks green" if pr.get("checks_ok") else "checks red at head")
    )
    if pr.get("approval_ok"):
        results.append(GateResult(5, "pass", "approved at head"))
    elif enforce_approval:
        results.append(GateResult(5, "fail", "no approval at head"))
    else:
        # Stage 1: advisory — evaluated and recorded, never blocks (FR-007).
        results.append(GateResult(5, "advisory", "no approval at head (advisory)"))
    area_ok = pr.get("area") in VALID_AREAS
    results.append(
        GateResult(6, "pass" if area_ok else "fail",
                   "Area: %s" % pr.get("area") if area_ok else "bad Area: %r" % pr.get("area"))
    )
    return results


def gates_allow_merge(results, enforce_approval=False):
    return all(r.status in ("pass", "advisory") for r in results)


def failure_label(gate, enforce_approval=False):
    if gate == 1:
        return None
    if gate == 5 and not enforce_approval:
        return None
    return GATE_LABELS.get(gate)


@dataclass
class FailureAction:
    kind: str  # exit | relabel
    label: str | None
    comment: str
    comments: list = field(default_factory=list)

    def __post_init__(self):
        if self.kind == "relabel":
            self.comments = [self.comment]


def failure_action(gate, detail="", enforce_approval=False):
    if gate == 1:
        return FailureAction(kind="exit", label=None, comment="")
    label = failure_label(gate, enforce_approval)
    comment = "Merge queue: check %d (%s) failed%s. Removed %s, added %s." % (
        gate, GATE_NAMES[gate],
        (": " + detail) if detail else "",
        MERGE_LABEL, label,
    )
    return FailureAction(kind="relabel", label=label, comment=comment)


# Gate 4 reads Actions check runs, not just the legacy combined-status API:
# a head with only check runs reports state `pending`, total_count 0 there.
PASS_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})
FAIL_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out", "action_required"})

# A pending check older than this is stuck, not slow: route the PR out.
STALE_PENDING_S = 3600


def _started_at_s(value):
    """Epoch seconds for a check-run started_at, or None when unknown."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        v = value.strip()
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        return datetime.fromisoformat(v).timestamp()
    except ValueError:
        return None


def _newest_key(run):
    """Sort key for the newest-per-name collapse: the greatest wins."""
    s = _started_at_s(run.get("started_at"))
    if s is None and (run.get("status") or "").strip() != "completed":
        # Queued runs have no started_at yet; rank the in-flight re-run
        # above completed siblings so the gate waits instead of merging.
        return (True, float("inf"), run.get("details_url") or "")
    return (s is not None, s or 0, run.get("details_url") or "")


def is_queue_run(run):
    """True for the merge queue's own `merge` job (workflow `merge-queue`).

    While it runs it appears among the head's check runs as in_progress and
    must not gate the PR it is about to merge. Match it exactly: job name
    `merge` plus, inside Actions, our own workflow run id in details_url.
    A real check from another workflow that happens to be named `merge`
    carries a different run id and still counts.
    """
    if not isinstance(run, dict):
        return (run or "").strip() == "merge"
    if (run.get("name") or "").strip() != "merge":
        return False
    own = os.environ.get("GITHUB_RUN_ID", "")
    if not own:
        return True  # local/dry-run: the exact name is the only signal
    return "/actions/runs/%s/" % own in (run.get("details_url") or "")


def classify_checks(status_state, runs, now=None):
    """Fold legacy commit statuses + check runs into pass|fail|wait.

    status_state is None when zero commit statuses exist (the legacy API
    always says pending then). Only the newest run per check name counts, so
    a re-run green at the same SHA passes. A fail anywhere wins over a wait.
    Zero check runs plus zero statuses means no CI ever reported: fail so the
    PR is routed out instead of waiting forever. A pending check older than
    STALE_PENDING_S is stuck, not slow, and fails the same way.
    """
    if now is None:
        now = time.time()
    failed = False
    waiting = False
    pending_since = []
    relevant = [r for r in (runs or [])
                if isinstance(r, dict) and not is_queue_run(r)]
    latest = {}
    for r in relevant:
        name = r.get("name") or ""
        if name not in latest or _newest_key(r) > _newest_key(latest[name]):
            latest[name] = r
    relevant = list(latest.values())
    for r in relevant:
        status = (r.get("status") or "").strip()
        conclusion = r.get("conclusion")
        conclusion = conclusion.strip() if isinstance(conclusion, str) and conclusion.strip() else None
        if status and status != "completed":
            waiting = True
            pending_since.append(_started_at_s(r.get("started_at")))
        elif conclusion in PASS_CONCLUSIONS:
            continue
        elif conclusion in FAIL_CONCLUSIONS:
            failed = True
        elif conclusion is None:
            waiting = True
            pending_since.append(_started_at_s(r.get("started_at")))
        else:
            failed = True  # unknown completed conclusion: fail closed
    if status_state in ("failure", "error", "failed"):
        failed = True
    elif status_state not in ("success", None):
        waiting = True  # "pending" or anything unexpected: wait, do not fail
    if failed:
        return "fail"
    if waiting:
        if (pending_since and all(
                s is not None and now - s > STALE_PENDING_S for s in pending_since)):
            return "fail"  # every pending check is stuck: route the PR out
        return "wait"
    if not relevant and status_state is None:
        return "fail"  # no checks at all: fail, do not wait forever
    return "pass"


def build_merge_args(n, title, area, note):
    return [
        "gh", "pr", "merge", str(n), "--squash",
        "--subject", "%s (#%s)" % (title, n),
        "--body", "Area: %s\nRelease-note: %s" % (area, note),
    ]


def build_revert_subject(subject):
    return "revert: %s — dev CI failed" % subject


def build_revert_body(sha, run_url):
    return "This reverts commit %s.\n\ndev CI run: %s" % (sha, run_url)


def build_close_comment(sha):
    return "Merged as %s." % sha


def body_closing_numbers(body):
    if not body:
        return []
    return list(dict.fromkeys(int(m.group(1)) for m in CLOSING_KEYWORD_RE.finditer(body)))


def build_reopen_comment(run_url):
    return "Reverted: dev CI failed (%s). Fix with agent:ci-fix." % run_url


class MergeQueue:
    def __init__(self, repo, base=INTEGRATION_BRANCH, dry_run=False, enforce_approval=False):
        self.repo = repo
        self.base = base
        self.dry_run = dry_run
        self.enforce_approval = enforce_approval

    def _run(self, args, mutating=False):
        if mutating and self.dry_run:
            raise AssertionError("mutation attempted in --dry-run: %r" % (args,))
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError("command failed: %s\n%s" % (" ".join(args), proc.stderr))
        return proc.stdout.strip()

    def _read(self, args):
        return self._run(args, mutating=False)

    def _mutate(self, args):
        if self.dry_run:
            print("  [dry-run] would run: %s" % " ".join(args))
            return ""
        return self._run(args, mutating=True)

    def require_token(self):
        token = os.environ.get("GH_TOKEN", "")
        if not token:
            raise SystemExit(
                "missing GH_TOKEN: export it from secrets.FLEET_TOKEN "
                "(never the ephemeral workflow credential)"
            )
        return token

    # -- live reads -----------------------------------------------------

    def open_queue(self):
        out = self._read([
            "gh", "pr", "list", "--repo", self.repo, "--state", "open",
            "--label", MERGE_LABEL, "--base", self.base,
            "--json", "number,title,baseRefName,headRefOid,mergeable,labels,body",
        ])
        prs = json.loads(out or "[]")
        for pr in prs:
            names = [lab["name"] for lab in pr.get("labels", [])]
            pr["is_p0"] = P0_LABEL in names
            pr["merge_labeled_at"] = self.label_time(pr["number"])
        return prs

    def label_time(self, n):
        out = self._read([
            "gh", "api", "repos/%s/issues/%d/events" % (self.repo, n),
            "--paginate", "-q",
            '[.[] | select(.event=="labeled" and .label.name=="%s")]'
            " | max_by(.created_at) | .created_at // empty" % MERGE_LABEL,
        ])
        return out.strip().strip('"') or ""

    def dev_head(self):
        return self._read([
            "gh", "api", "repos/%s/branches/%s" % (self.repo, self.base),
            "-q", ".commit.sha",
        ])

    def latest_ci_run(self):
        out = self._read([
            "gh", "run", "list", "--repo", self.repo, "--workflow", "ci",
            "--branch", self.base, "--limit", "1",
            "--json", "databaseId,status,conclusion,headSha,url",
        ])
        runs = json.loads(out or "[]")
        return runs[0] if runs else None

    def commit_status(self, sha):
        return self._read([
            "gh", "api", "repos/%s/commits/%s/status" % (self.repo, sha),
            "-q", ".state",
        ])

    def commit_status_count(self, sha):
        out = self._read([
            "gh", "api", "repos/%s/commits/%s/status" % (self.repo, sha),
            "-q", ".total_count",
        ])
        try:
            return int((out or "").strip().strip('"') or 0)
        except ValueError:
            return 0

    def check_runs(self, sha):
        """Check runs on a head SHA (one dict per line, pagination-safe)."""
        out = self._read([
            "gh", "api", "repos/%s/commits/%s/check-runs" % (self.repo, sha),
            "--paginate", "-q",
            ".check_runs[] | {name, status, conclusion, details_url, started_at}",
        ])
        runs = []
        for line in (out or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                runs.append(obj)
        return runs

    def head_checks(self, sha):
        """Gate-4 verdict for a head SHA: pass|fail|wait."""
        try:
            state = (self.commit_status(sha) or "").strip().strip('"') or None
        except RuntimeError:
            return "wait"  # status API down: retry next run
        try:
            count = self.commit_status_count(sha)
        except RuntimeError:
            count = 1 if state else 0
        if not count:
            state = None  # zero commit statuses: the legacy API always says pending
        try:
            runs = self.check_runs(sha)
        except RuntimeError:
            return "wait"  # checks API down: retry next run, never legacy fallback
        return classify_checks(state, runs)

    def approval_at_head(self, n, head_sha):
        out = self._read([
            "gh", "api", "repos/%s/pulls/%d/reviews" % (self.repo, n),
            "--paginate", "-q",
            '[.[] | select(.state=="APPROVED" and .commit_id=="%s")] | length' % head_sha,
        ])
        return (out.strip() not in ("", "0"))

    def pr_body(self, n):
        try:
            return self._read([
                "gh", "pr", "view", str(n), "--repo", self.repo,
                "--json", "body", "-q", ".body",
            ]) or ""
        except RuntimeError:
            return ""

    def closing_issues(self, n, want="OPEN", body=None):
        """Issue numbers the PR resolves (GraphQL closingIssuesReferences).

        Structured references win when reported, including when none match
        `want`. Only an empty reported list falls back to body keywords;
        an unreadable response returns [] with no fallback.
        """
        owner, name = self.repo.split("/", 1)
        query = (
            "{repository(owner:%s,name:%s){pullRequest(number:%d)"
            "{closingIssuesReferences(first:20){nodes{number,state}}}}}"
        ) % (json.dumps(owner), json.dumps(name), n)
        try:
            out = self._read([
                "gh", "api", "graphql", "-f", "query=" + query,
                "--jq", ".data.repository.pullRequest.closingIssuesReferences.nodes",
            ])
        except RuntimeError:
            return []
        try:
            nodes = json.loads(out or "[]")
        except json.JSONDecodeError:
            return []
        if not isinstance(nodes, list):
            return []
        if nodes:
            return [x["number"] for x in nodes
                    if x.get("state") == want and isinstance(x.get("number"), int)]
        if body is None:
            body = self.pr_body(n)
        return body_closing_numbers(body)

    # -- live mutations --------------------------------------------------

    def relabel_failure(self, n, action):
        self._mutate(["gh", "pr", "edit", str(n), "--repo", self.repo,
                      "--remove-label", MERGE_LABEL, "--add-label", action.label])
        self._mutate(["gh", "pr", "comment", str(n), "--repo", self.repo,
                      "--body", action.comment])

    def squash_merge(self, n, title, area, note):
        self._mutate(build_merge_args(n, title, area, note)[:3]
                      + ["--repo", self.repo] + build_merge_args(n, title, area, note)[3:])

    def close_issues(self, numbers, sha):
        for num in numbers:
            state = self._read(["gh", "issue", "view", str(num),
                                "--repo", self.repo, "--json", "state", "-q", ".state"])
            if state != "OPEN":
                continue
            self._mutate(["gh", "issue", "close", str(num), "--repo", self.repo,
                          "--comment", build_close_comment(sha)])

    def rerun_failed(self, run_id):
        self._mutate(["gh", "run", "rerun", "--repo", self.repo,
                      "--failed", str(run_id)])

    def run_attempt(self, run_id):
        """Current attempt number of a workflow run."""
        out = self._read(["gh", "run", "view", str(run_id), "--repo", self.repo,
                          "--json", "attempt", "-q", ".attempt"])
        try:
            return int(out.strip())
        except (TypeError, ValueError):
            return 0

    def wait_for_run(self, run_id, timeout_s=600, interval_s=30, min_attempt=None):
        """Poll until the run is completed on an attempt worth judging.

        Attempts older than min_attempt are ignored: right after
        `gh run rerun` the API still reports the previous attempt's
        completed/failure, and judging it would revert an innocent commit.
        """
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            out = self._read(["gh", "run", "view", str(run_id), "--repo", self.repo,
                              "--json", "status,conclusion,attempt", "-q",
                              '"\\(.status) \\(.conclusion) \\(.attempt)"'])
            status, _, rest = out.partition(" ")
            conclusion, _, attempt = rest.rpartition(" ")
            try:
                attempt_n = int(attempt.strip())
            except (TypeError, ValueError):
                attempt_n = 0
            if min_attempt is not None and attempt_n < min_attempt:
                time.sleep(interval_s)
                continue
            if status == "completed":
                return conclusion.strip() or "timed_out"
            time.sleep(interval_s)
        return "timed_out"

    def wait_for_rerun_start(self, run_id, before=0, timeout_s=120, interval_s=5):
        """Wait until run_attempt exceeds `before` (API lag guard)."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.run_attempt(run_id) > before:
                return True
            time.sleep(interval_s)
        return False

    def revert_newest(self, subject, sha, run_url):
        self._mutate(["git", "revert", "--no-commit", sha])
        self._mutate(["git", "-c", "user.name=%s" % BOT_NAME,
                      "-c", "user.email=%s" % BOT_EMAIL,
                      "commit", "-m", build_revert_subject(subject),
                      "-m", build_revert_body(sha, run_url)])
        self._mutate(["git", "push", "origin", "HEAD:%s" % self.base])

    def reopen_issues(self, numbers, run_url):
        for num in numbers:
            try:
                state = self._read(["gh", "issue", "view", str(num),
                                    "--repo", self.repo, "--json", "state", "-q", ".state"])
            except RuntimeError:
                continue
            if state != "CLOSED":
                continue
            self._mutate(["gh", "issue", "reopen", str(num), "--repo", self.repo,
                          "--comment", build_reopen_comment(run_url)])
            self._mutate(["gh", "issue", "edit", str(num), "--repo", self.repo,
                          "--add-label", "agent:ci-fix"])

    # -- flows ------------------------------------------------------------

    def handle_red_dev(self, run, start_timeout_s=120, run_timeout_s=600,
                         poll_interval_s=5):
        """Retry failed jobs once, then revert the newest squash (FR-010/11).

        The retry is judged only on the NEW attempt: `before` is recorded
        first and the queue polls until a higher attempt completes. If the
        rerun cannot start or no new attempt appears, the queue exits with
        "no-revert" — it never reverts on an attempt it did not see finish.
        """
        print("dev CI red: %s — rerunning failed jobs once" % run["url"])
        try:
            before = self.run_attempt(run["databaseId"])
        except RuntimeError as exc:
            print("cannot read run attempt (%s) — exit, no revert" % exc)
            return "no-revert"
        try:
            self.rerun_failed(run["databaseId"])
        except RuntimeError as exc:
            print("rerun not started (%s) — waiting for the in-flight attempt" % exc)
            conclusion = self.wait_for_run(run["databaseId"], timeout_s=run_timeout_s,
                                           interval_s=poll_interval_s,
                                           min_attempt=before)
            if conclusion == "success":
                print("retry green — no revert, resuming")
                return "green"
            print("rerun never started — exit, no revert")
            return "no-revert"
        if self.dry_run:
            print("  [dry-run] gate 1 (red-dev path): would poll, then revert on red")
            return "dry-run"
        if not self.wait_for_rerun_start(run["databaseId"], before=before,
                                         timeout_s=start_timeout_s,
                                         interval_s=poll_interval_s):
            print("rerun attempt never appeared — exit, no revert")
            return "no-revert"
        conclusion = self.wait_for_run(run["databaseId"], timeout_s=run_timeout_s,
                                       interval_s=poll_interval_s,
                                       min_attempt=before + 1)
        if conclusion == "success":
            print("retry green — no revert, resuming")
            return "green"
        head = self.dev_head()
        subject = self._read(["git", "log", "-1", "--format=%s", head]) if head else "unknown"
        self.revert_newest(subject, head, run["url"])
        match = re.search(r"\(#(\d+)\)\s*$", subject or "")
        numbers = self.closing_issues(int(match.group(1)), want="CLOSED") if match else []
        self.reopen_issues(numbers, run["url"])
        return "reverted"

    def pr_gate_inputs(self, pr):
        trailers = parse_trailers(pr.get("body", ""))
        note, fallback = resolve_note(pr.get("body", ""), pr.get("title", ""))
        head = pr.get("headRefOid", "")
        checks = self.head_checks(head) if head else "fail"
        return {
            "base_ok": pr.get("baseRefName") == self.base,
            "base": pr.get("baseRefName"),
            "mergeable": pr.get("mergeable") == "MERGEABLE",
            "checks_ok": checks == "pass",
            "checks_pending": checks == "wait",
            "approval_ok": self.approval_at_head(pr["number"], head) if head else False,
            "area": trailers.area,
            "note": note,
            "note_fallback": fallback,
        }

    def run_once(self):
        # Gate 1 first: latest ci on the dev head must be green.
        head = self.dev_head()
        run = self.latest_ci_run()
        if not run or run.get("headSha") != head or run.get("conclusion") != "success":
            url = (run or {}).get("url", "none")
            if run and run.get("headSha") == head and run.get("conclusion") not in (None, "success") and run.get("status") == "completed":
                print("gate 1 dev-CI: FAIL (%s) — entering red-dev path" % url)
                return self.handle_red_dev(run)
            print("gate 1 dev-CI: FAIL (missing or stale for %s) — exit, no mark change" % head)
            return "gate1-exit"
        print("gate 1 dev-CI: pass (%s)" % head)

        queue = self.open_queue()
        if not queue:
            print("queue empty — nothing to merge")
            return "empty"
        saw_pending = False
        while queue:
            pr = select_candidate(queue)
            queue = [p for p in queue if p["number"] != pr["number"]]
            print("candidate: #%d %s" % (pr["number"], pr.get("title", "")))
            inputs = self.pr_gate_inputs(pr)
            if inputs.get("checks_pending"):
                print("  gate 4 %s: wait — checks still running, skip, no mark change"
                      % GATE_NAMES[4])
                saw_pending = True
                continue
            results = evaluate_gates(True, inputs, self.enforce_approval)
            for r in results:
                print("  gate %d %s: %s — %s" % (r.number, GATE_NAMES[r.number], r.status, r.detail))
            if inputs.get("note_fallback"):
                print("  note: PR body has no release note — using PR title")
            if gates_allow_merge(results, self.enforce_approval):
                note = inputs["note"]
                print("all gates pass — squash-merging #%d" % pr["number"])
                self.squash_merge(pr["number"], pr.get("title", ""), inputs["area"], note)
                if self.dry_run:
                    print("  [dry-run] would close linked issues naming the squash SHA")
                    return "merged-dry-run"
                numbers = self.closing_issues(pr["number"], body=pr.get("body") or "")
                new_head = self.dev_head()
                self.close_issues(numbers, new_head)
                return "merged"
            for r in results:
                if r.status == "fail":
                    action = failure_action(r.number, r.detail, self.enforce_approval)
                    print("  gate %d failed — %s %s" % (r.number, action.kind, action.label or ""))
                    self.relabel_failure(pr["number"], action)
                    break
        return "gate4-wait" if saw_pending else "no-mergeable-candidate"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Merge queue into dev.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the selection and per-gate results; mutate nothing")
    parser.add_argument("--base", default=INTEGRATION_BRANCH)
    parser.add_argument("--repo", default="")
    parser.add_argument("--enforce-approval", action="store_true",
                        help="Stage 2: approval mismatch blocks and routes to agent:review")
    args = parser.parse_args(argv)
    repo = args.repo or subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    if not repo:
        raise SystemExit("cannot determine repo: pass --repo owner/name")
    queue = MergeQueue(repo=repo, base=args.base, dry_run=args.dry_run,
                       enforce_approval=args.enforce_approval)
    if not args.dry_run:
        queue.require_token()
    print("merge-queue --dry-run" if args.dry_run else "merge-queue")
    print("repo: %s base: %s" % (repo, args.base))
    print("result: %s" % queue.run_once())
    return 0


if __name__ == "__main__":
    sys.exit(main())
