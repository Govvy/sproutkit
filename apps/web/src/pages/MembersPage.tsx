import { useState, type ReactElement } from "react";
import { useCan, useCreate, useCustomMutation, useGetIdentity, useGo, useInvalidate, useNavigation, useUpdate } from "@refinedev/core";
import { Link } from "react-router";
import { useWorkspaceList } from "../hooks/useWorkspaceQuery";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { DeleteButton } from "../components/refine-ui/buttons/delete";
import { ListView, ListViewHeader } from "../components/refine-ui/views/list-view";
import { ListPager } from "../components/ListPager";
import { EmptyRow, StatusBadge, formatDate } from "../components/ui";
import { UserAvatar } from "@/components/ui/user-avatar";
import { UserProfileDialog } from "@/components/UserProfileDialog";

import { IDENTITY_QUERY_OPTIONS, useWorkspace } from "../contexts/WorkspaceContext";
import { canResendInvitation, canRevokeInvitation, invitationStatus } from "./invitation-actions";
import { resolveInviteRole } from "./invite-role";
import {
  canDesignateSupportUser,
  canReactivateMember,
  canSuspendMember,
  canUndesignateSupportUser,
} from "./member-actions";
import { assignableRoles, rolePickerCapNotice } from "./role-picker-cap";
import { isWorkspaceAdmin } from "./settings/workspace/WorkspaceSettingsLayout";
import { isManagerRoleName, isOwnerRoleName } from "./role-name";
import type { Identity, Invitation, Member, Role } from "../types";
import { getDisplayNameFromRow } from "../types";

const PAGE_SIZE = 10;
// The role pickers need every role, ordered by the endpoint. Capped at the
// backend's page ceiling: past it the pickers drop the tail, so both surfaces
// carrying a picker disclose it via rolePickerCapNotice.
const ROLES_PAGE_SIZE = 100;

// One notice per picker, so one id each: aria-describedby resolves to the
// element carrying the id, and a shared id would point both pickers at the
// first paragraph.
const MEMBERS_ROLE_CAP_ID = "members-role-cap";
const INVITE_ROLE_CAP_ID = "invite-role-cap";

// The explicit return type keeps the annotation honest: a `text && <p>` body
// would widen it to `string | ReactElement | null` and fail the typecheck.
// The id sits on the span, not the paragraph, so the triggers' aria-describedby
// resolves to the notice sentence without the link appended to it.
// `listUrl("roles")` is the settings route holding the role list and the
// create-role dialog. `link` is its label, or null when the caller may not open
// that route: the roles settings layout guards itself, so a link there is a dead
// end, and a label promising the dropped roles is false because that list caps
// at one page too. The two notices label it differently so a links list can tell
// them apart.
const RoleCapNotice = ({
  id,
  text,
  link,
}: {
  id: string;
  text: string | null;
  link: string | null;
}): ReactElement | null => {
  const { listUrl } = useNavigation();
  if (!text) return null;
  return (
    <p className="text-muted-foreground text-sm">
      <span id={id}>{text}</span>
      {link && (
        <>
          {" "}
          <Link className="underline" to={listUrl("roles")}>
            {link}
          </Link>
        </>
      )}
    </p>
  );
};

export function MembersPage() {
  const [selectedMember, setSelectedMember] = useState<Member | null>(null);
  const [membersPage, setMembersPage] = useState(1);
  const [invitesPage, setInvitesPage] = useState(1);
  const { workspace } = useWorkspace();
  const { data: identity } = useGetIdentity<Identity>({ queryOptions: IDENTITY_QUERY_OPTIONS });
  const { result: membersResult } = useWorkspaceList<Member>({
    resource: "members",
    pagination: { currentPage: membersPage, pageSize: PAGE_SIZE },
    sorters: [{ field: "created_at", order: "desc" }],
  });
  const { result: rolesResult } = useWorkspaceList<Role>({
    resource: "roles",
    pagination: { currentPage: 1, pageSize: ROLES_PAGE_SIZE },
  });
  const { data: canManage } = useCan({ resource: "members", action: "edit" });
  const { data: canDelete } = useCan({ resource: "members", action: "delete" });
  // The invitations section is gated on invitations:create, not on the invite
  // button alone: GET /invitations requires MEMBER_CREATE (invitations.py:64).
  // A role holding member:delete without member:create therefore gets no section,
  // which leaves the canRevoke gate below unreachable for it.
  const { data: canInvite } = useCan({ resource: "invitations", action: "create" });
  const { data: canRevoke } = useCan({ resource: "invitations", action: "delete" });
  // Profile editing is a distinct scope from role management (member:update).
  const { data: canEditProfiles } = useCan({ resource: "member-profiles", action: "edit" });
  const go = useGo();
  const { result: invitationsResult } = useWorkspaceList<Invitation>({
    resource: "invitations",
    pagination: { currentPage: invitesPage, pageSize: PAGE_SIZE },
    sorters: [{ field: "created_at", order: "desc" }],
    queryOptions: { enabled: !!canInvite?.can },
  });
  const { mutate: changeRole } = useUpdate();
  const { mutate: invite, mutation } = useCreate();
  const { mutate: resend } = useCustomMutation();
  const invalidate = useInvalidate();
  const refreshInvitations = () => invalidate({ resource: "invitations", invalidates: ["list"] });
  const [email, setEmail] = useState("");
  const [inviteRoleId, setInviteRoleId] = useState("");

  const rows = membersResult?.data ?? [];
  const membersTotal = membersResult?.total ?? 0;
  const roleOptions = rolesResult?.data ?? [];
  const invitations = invitationsResult?.data ?? [];
  const invitesTotal = invitationsResult?.total ?? 0;
  // The pickers and the notice count this one list, so the notice can never
  // claim a role the dropdown does not offer.
  const assignable = assignableRoles(roleOptions);
  const roleCapNotice = rolePickerCapNotice(rolesResult?.total ?? 0, roleOptions);

  const myRole = identity?.workspaces.find((w) => w.id === workspace?.id)?.role;
  const canManageRoles = !!canManage?.can && isManagerRoleName(myRole);
  // The roles settings route guards itself with isWorkspaceAdmin, so the link is
  // gated on that predicate and not on the notice's own gate: member:create
  // alone lets a non-admin inviter read the notice and reach only "Access
  // denied". Using that predicate is also why no permission logic is duplicated.
  const canOpenRolesSettings = isWorkspaceAdmin(identity, workspace?.id);
  // Describe by the notice only where it renders: it is gated per section, and
  // it stays null until the role page is short.
  const memberRoleCapId = canManageRoles && roleCapNotice ? MEMBERS_ROLE_CAP_ID : undefined;
  const inviteRoleCapId = canInvite?.can && roleCapNotice ? INVITE_ROLE_CAP_ID : undefined;
  const { mutate: memberAction } = useCustomMutation();

  const suspend = (m: Member, suspendIt: boolean) => {
    memberAction(
      {
        url: `members/${m.membership_id}/${suspendIt ? "suspend" : "reactivate"}`,
        method: "post",
        values: {},
        successNotification: { message: suspendIt ? "Member suspended" : "Member reactivated", type: "success" },
      },
      { onSuccess: () => invalidate({ resource: "members", invalidates: ["list"] }) },
    );
  };

  const setSupportDesignation = (m: Member, designated: boolean) => {
    memberAction(
      {
        url: `members/${m.membership_id}/${designated ? "designate-support" : "undesignate-support"}`,
        method: "post",
        values: {},
        successNotification: {
          message: designated
            ? "Member designated as support user"
            : "Support designation removed",
          type: "success",
        },
      },
      { onSuccess: () => invalidate({ resource: "members", invalidates: ["list"] }) },
    );
  };

  const roleName = (roleId: string) => roleOptions.find((r) => r.id === roleId)?.name;
  // Resolved against the picker's own list: an id the picker no longer offers
  // leaves the submit blocked rather than sending a role the server dropped,
  // and the trigger label reads from it too, as in GeneralSection.
  const inviteRole = resolveInviteRole(assignable, inviteRoleId);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !inviteRole) return;
    invite(
      {
        resource: "invitations",
        values: { email, role_id: inviteRole.id },
        successNotification: { message: "Invitation sent", type: "success" },
      },
      {
        onSuccess: () => {
          setEmail("");
          setInviteRoleId("");
          setInvitesPage(1);
        },
      },
    );
  };

  return (
    <ListView>
      <ListViewHeader title="Members" canCreate={false} />
      {canManageRoles && (
        <RoleCapNotice
          id={MEMBERS_ROLE_CAP_ID}
          text={roleCapNotice}
          link={canOpenRolesSettings ? "Manage roles in settings" : null}
        />
      )}
      <div className="border-border overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Role</TableHead>
              <TableHead>Change role</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Joined</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((m) => {
              const name = getDisplayNameFromRow(m);
              return (
                <TableRow key={m.membership_id}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <UserAvatar
                        name={name}
                        email={m.email}
                        avatarUrl={m.avatar_url}
                        sizeClassName="h-8 w-8"
                        fallbackClassName="text-xs"
                        firstName={m.first_name}
                        lastName={m.last_name}
                        onClick={() => setSelectedMember(m)}
                      />
                      <div className="flex flex-col">
                        <p className="font-medium">{name}</p>
                        <p className="text-muted-foreground text-xs">{m.email}</p>
                      </div>
                    </div>
                  </TableCell>
                <TableCell>{m.role}</TableCell>
                <TableCell>
                  {canManageRoles && !isOwnerRoleName(m.role) ? (
                    <Select
                      value={m.role_id}
                      onValueChange={(roleId) =>
                        changeRole({
                          resource: "members",
                          id: m.membership_id,
                          values: { role_id: roleId },
                          successNotification: { message: "Role updated", type: "success" },
                        })
                      }
                    >
                      <SelectTrigger className="w-36" aria-describedby={memberRoleCapId}>
                        <SelectValue>
                          {assignable.find((r) => r.id === m.role_id)?.name ?? m.role}
                        </SelectValue>
                      </SelectTrigger>
                      <SelectContent>
                        {assignable.map((r) => (
                          <SelectItem key={r.id} value={r.id}>
                            {r.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell>
                  <StatusBadge status={m.status} />
                  {m.is_support_user && (
                    <Badge variant="secondary" className="ml-2">
                      Support user
                    </Badge>
                  )}
                </TableCell>
                <TableCell className="text-muted-foreground">{formatDate(m.joined_at)}</TableCell>
                <TableCell className="text-right">
                  <div className="flex justify-end gap-1">
                    {/* The editor targets other members: your own profile lives
                        in Settings → Profile, where the delegated session and
                        password routes would refuse to act on you. */}
                    {canEditProfiles?.can && m.id !== identity?.id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => go({ to: `/users/${m.id}/settings` })}
                      >
                        Edit
                      </Button>
                    )}
                    {canManageRoles && !isOwnerRoleName(m.role) && canSuspendMember(m) && (
                      <Button variant="ghost" size="sm" onClick={() => suspend(m, true)}>
                        Suspend
                      </Button>
                    )}
                    {canManageRoles && canReactivateMember(m) && (
                      <Button variant="ghost" size="sm" onClick={() => suspend(m, false)}>
                        Reactivate
                      </Button>
                    )}
                    {canManageRoles && canDesignateSupportUser(m) && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setSupportDesignation(m, true)}
                      >
                        Designate support user
                      </Button>
                    )}
                    {canManageRoles && canUndesignateSupportUser(m) && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setSupportDesignation(m, false)}
                      >
                        Remove support user
                      </Button>
                    )}
                    {canDelete?.can && !isOwnerRoleName(m.role) && (
                      <DeleteButton
                        resource="members"
                        recordItemId={m.membership_id}
                        variant="ghost"
                        size="sm"
                      />
                    )}
                  </div>
                </TableCell>
              </TableRow>
              );
            })}
            {rows.length === 0 && <EmptyRow colSpan={6}>No members yet.</EmptyRow>}
          </TableBody>
        </Table>
      </div>
      <ListPager
        page={membersPage}
        pageSize={PAGE_SIZE}
        total={membersTotal}
        onPageChange={setMembersPage}
      />

      {canInvite?.can && (
        <section className="flex flex-col gap-4">
          <div className="flex flex-col gap-1">
            <h3 className="text-lg font-semibold">Invited members</h3>
            <p className="text-muted-foreground text-sm">
              Invitations sent to join this workspace.
            </p>
          </div>
          <form
            onSubmit={submit}
            className="border-border flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-end"
          >
            <div className="flex flex-1 flex-col gap-2">
              <Label htmlFor="invite-email">Email</Label>
              <Input
                id="invite-email"
                placeholder="person@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label>Role</Label>
              <Select value={inviteRole?.id ?? ""} onValueChange={setInviteRoleId}>
                <SelectTrigger className="w-40" aria-describedby={inviteRoleCapId}>
                  <SelectValue placeholder="Role">{inviteRole?.name ?? ""}</SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {assignable.map((r) => (
                    <SelectItem key={r.id} value={r.id}>
                      {r.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <RoleCapNotice
                id={INVITE_ROLE_CAP_ID}
                text={roleCapNotice}
                link={canOpenRolesSettings ? "See roles in settings" : null}
              />
            </div>
            <Button type="submit" disabled={mutation.isPending || !email.trim() || !inviteRole}>
              {mutation.isPending ? "Sending…" : "Invite"}
            </Button>
          </form>
          <div className="border-border overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Email</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Expires</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {invitations.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell>{i.email}</TableCell>
                    <TableCell>{roleName(i.role_id) ?? "—"}</TableCell>
                    <TableCell>
                      <StatusBadge status={invitationStatus(i)} />
                    </TableCell>
                    <TableCell className="text-muted-foreground">{formatDate(i.expires_at)}</TableCell>
                    <TableCell className="text-muted-foreground">{formatDate(i.created_at)}</TableCell>
                    <TableCell className="text-right">
{/* revoke and resend are owner/admin role checks server-side */}
                      <div className="flex justify-end gap-1">
                        {canManageRoles && canRevoke?.can && canRevokeInvitation(i) && (
                          <DeleteButton
                            resource="invitations"
                            recordItemId={i.id}
                            variant="ghost"
                            size="sm"
                          />
                        )}
                        {canManageRoles && canResendInvitation(i) && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() =>
                              resend(
                                {
                                  url: `invitations/${i.id}/resend`,
                                  method: "post",
                                  values: {},
                                  successNotification: { message: "Invitation re-sent", type: "success" },
                                },
                                {
                                  // A 409 means the server already made the invitation
                                  // terminal, so the cached row is stale either way.
                                  onSuccess: refreshInvitations,
                                  onError: refreshInvitations,
                                },
                              )
                            }
                          >
                            Re-send
                          </Button>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
                {invitations.length === 0 && <EmptyRow colSpan={6}>No invitations yet.</EmptyRow>}
              </TableBody>
            </Table>
          </div>
          <ListPager
            page={invitesPage}
            pageSize={PAGE_SIZE}
            total={invitesTotal}
            onPageChange={setInvitesPage}
          />
        </section>
      )}
      <UserProfileDialog
        userId={selectedMember?.id ?? null}
        open={!!selectedMember}
        onOpenChange={(open) => {
          if (!open) setSelectedMember(null);
        }}
        fallback={
          selectedMember
            ? {
                display_name: getDisplayNameFromRow(selectedMember),
                email: selectedMember.email,
                avatar_url: selectedMember.avatar_url,
                first_name: selectedMember.first_name,
                last_name: selectedMember.last_name,
              }
            : undefined
        }
      />
    </ListView>
  );
}
