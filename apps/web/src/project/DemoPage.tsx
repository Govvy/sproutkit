import { useCan } from "@refinedev/core";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  ListView,
  ListViewHeader,
} from "../components/refine-ui/views/list-view";
import type { ProjectDemoItem } from "./types";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useAuthConfig } from "../components/AuthConfig";

/**
 * Demo page proving the project extension seams. Static rows only — no
 * `dataProvider` call, so the demo is frontend-only with no backend impact.
 * Gated with `useCan` on the project resource exactly like a built-in
 * permission-gated page.
 */
const ROWS: ProjectDemoItem[] = [
  {
    id: "demo-1",
    name: "Example widget",
    status: "active",
    description: "First row contributed entirely from src/project/.",
  },
  {
    id: "demo-2",
    name: "Archived gadget",
    status: "archived",
    description: "Second row showing a non-active status variant.",
  },
];

export function DemoPage() {
  const { data: canView, isLoading } = useCan({ resource: "project-demo", action: "list" });
  if (isLoading) return null;
  if (canView && !canView.can) {
    return (
      <div className="mx-auto max-w-2xl py-12 text-center">
        <h2 className="text-xl font-semibold">Access denied</h2>
        <p className="text-muted-foreground mt-2 text-sm">
          You do not have permission to view the project demo page.
        </p>
        <Button variant="outline" asChild className="mt-4">
          <Link to="/">Back to dashboard</Link>
        </Button>
      </div>
    );
  }
  return (
    <ListView>
      <ListViewHeader title="Project Demo" />
      <div className="border-border overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Description</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {ROWS.map((row) => (
              <TableRow key={row.id}>
                <TableCell className="font-medium">{row.name}</TableCell>
                <TableCell>
                  <Badge variant={row.status === "active" ? "default" : "secondary"}>
                    {row.status}
                  </Badge>
                </TableCell>
                <TableCell className="text-muted-foreground">{row.description}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </ListView>
  );
}

/**
 * Demo for a project route declared access: "user" — signed-in only, no
 * workspace required. Ungated on purpose: the no-workspace reader is the
 * point of the guard kind, and the workspace context reports no active
 * workspace for such a user.
 */
export function DemoUserPage() {
  const { workspace } = useWorkspace();
  return (
    <ListView>
      <ListViewHeader title="Project Demo User Page" />
      <p className="text-muted-foreground text-sm">
        Signed-in demo page that needs no workspace. Active workspace: {workspace?.name ?? "none"}.
      </p>
    </ListView>
  );
}

/**
 * Demo for a project route declared access: "public" — no session required,
 * rendered outside the signed-in frame. Loads the public auth config like a
 * real public page would load its public data; the result is not displayed.
 */
export function DemoPublicPage() {
  useAuthConfig();
  return (
    <div className="mx-auto max-w-2xl py-12 text-center">
      <h1 className="text-xl font-semibold">Project Demo Public Page</h1>
      <p className="text-muted-foreground mt-2 text-sm">
        Public demo page: reachable with no session and no signed-in frame.
      </p>
    </div>
  );
}
