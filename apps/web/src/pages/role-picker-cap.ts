import { roleCapNotice } from "../lib/role-cap.ts";
import type { Role } from "../types";
import { isOwnerRoleName } from "./role-name.ts";

// The role pickers on MembersPage offer every role except the owner, so the
// offer and the notice count the same list: a notice counting a role the
// dropdown never lists misreports the cap. The owner is the row
// `is_owner_role_name` locks, so the filter and the notice agree with the
// backend on a row spelled `Owner` as well as on the seeded `owner`.
export const assignableRoles = (roles: Role[]): Role[] =>
  roles.filter((r) => !isOwnerRoleName(r.name));

// The roles endpoint answers with one capped page, so a workspace past that cap
// leaves both MembersPage pickers short of the full role list. `pickable` is the
// workspace total minus the owner rows this page holds, which is the workspace's
// owner count only because `_ROLE_RANK` ranks every owner row at 0, so page 1
// holds all of them as long as the page is not shorter than that count.
// Without an `X-Total-Count` the workspace total is unknown: simple-rest reports
// the page length as the total, so the page reads as complete and the notice
// stays suppressed. The floor covers a total below the owner count.
export const rolePickerCapNotice = (total: number, roles: Role[]): string | null => {
  const assignable = assignableRoles(roles);
  const pickable = Math.max(0, total - (roles.length - assignable.length));
  return roleCapNotice(assignable.length, pickable);
};
