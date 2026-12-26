// Pure: turns the PR groups into the flat rows the sidebar shows.
import type { PrGroup } from "./list";
import type { Row } from "./protocol";
import { UI } from "./ui-text";

/**
 * One row per GitHub repository followed by its PRs. PRs of repos in
 * `collapsed` (by repo key) are left out. `currentPath` marks the worktree
 * this window has open.
 */
export function buildRows(
  groups: readonly PrGroup[],
  currentPath: string | undefined,
  collapsed: ReadonlySet<string> = new Set(),
): Row[] {
  const rows: Row[] = [];
  for (const { key, repo, host, items } of groups) {
    const parentKey = `repo:${key}`;
    const open = !collapsed.has(key);
    rows.push({
      kind: "repo",
      key: parentKey,
      repo: key,
      label: repo.split("/").pop() ?? repo,
      tooltip: host === "github.com" ? repo : `${host}/${repo}`,
      expanded: open,
    });
    if (!open) continue;
    for (const { pr, path } of items) {
      rows.push({
        kind: "pr",
        key: `pr:${pr.url}`,
        label: pr.title,
        number: pr.number,
        state: pr.state,
        url: pr.url,
        path,
        tooltip: UI.prTooltip(pr, path),
        current: path === currentPath,
        parentKey,
      });
    }
  }
  return rows;
}
