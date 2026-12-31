import type { Member, MemberStatus } from "@/types";

type MemberRow = Pick<Member, "status">;

// The three tables below are also written in the API's `services/workspaces.py`;
// `apps/api/tests/test_member_status_table_parity.py` fails if they differ.

/**
 * A strict subset of the statuses `WorkspaceService.suspend_member` in
 * `apps/api/src/services/workspaces.py` will act on: it suspends any member
 * that is not already `suspended`, and returns an already-suspended one
 * unchanged. The subset drops `suspended`, where a suspend is a no-op
 * server-side. Adding a member to `MemberStatus` without deciding it here is a
 * type error, so a status the API grows later is refused until this table is
 * updated with it.
 */
const SUSPEND_ALLOWED: Record<MemberStatus, boolean> = {
  active: true,
  invited: true,
  suspended: false,
};

/** The inverse: `reactivate_member` rejects with 409 on anything not `suspended`. */
const REACTIVATE_ALLOWED: Record<MemberStatus, boolean> = {
  active: false,
  invited: false,
  suspended: true,
};

/**
 * `WorkspaceService.transfer_ownership` in
 * `apps/api/src/services/workspaces.py` rejects with 409 unless the target is
 * `active` ("new owner must be an active member"), so the same status decides
 * the candidate list. Adding a member to `MemberStatus` without deciding it
 * here is a type error.
 */
const TRANSFER_ELIGIBLE: Record<MemberStatus, boolean> = {
  active: true,
  invited: false,
  suspended: false,
};

export const canSuspendMember = (m: MemberRow): boolean =>
  SUSPEND_ALLOWED[m.status] ?? false;

export const canReactivateMember = (m: MemberRow): boolean =>
  REACTIVATE_ALLOWED[m.status] ?? false;

export const canReceiveOwnership = (m: MemberRow): boolean =>
  TRANSFER_ELIGIBLE[m.status] ?? false;

type SupportRow = Pick<Member, "status" | "is_support_user">;

/**
 * `WorkspaceService.set_support_designation` in `apps/api/src/services/workspaces.py`
 * designates only an active member (409 `member_not_designatable` otherwise) and
 * treats an already-designated member as a no-op, so designate is offered only
 * on an active member who is not designated yet.
 */
const DESIGNATE_ALLOWED: Record<MemberStatus, boolean> = {
  active: true,
  invited: false,
  suspended: false,
};

export const canDesignateSupportUser = (m: SupportRow): boolean =>
  (DESIGNATE_ALLOWED[m.status] ?? false) && !m.is_support_user;

/** Undesignating has no status restriction: any designated row can drop it. */
export const canUndesignateSupportUser = (m: SupportRow): boolean => !!m.is_support_user;
