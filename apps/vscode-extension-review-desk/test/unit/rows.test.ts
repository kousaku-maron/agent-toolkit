import { describe, expect, it } from "vitest";
import type { PrGroup } from "../../src/list";
import type { PullRequest } from "../../src/pr";
import { buildRows } from "../../src/rows";

const pr = (number: number, state: PullRequest["state"], repo = "o/web", host = "github.com"): PullRequest => ({
  number,
  title: `PR ${number}`,
  url: `https://${host}/${repo}/pull/${number}`,
  state,
  branch: `me/b${number}`,
  createdAt: "2026-12-01T00:00:00Z",
  repo,
  host,
  headRepo: repo,
});
const groups: PrGroup[] = [
  { key: "github.com/o/web", repo: "o/web", host: "github.com", items: [{ pr: pr(2, "draft"), path: "/w/b" }, { pr: pr(1, "open"), path: "/w/a" }] },
  { key: "ghe.example.com/acme/app", repo: "acme/app", host: "ghe.example.com", items: [{ pr: pr(3, "open", "acme/app", "ghe.example.com"), path: "/w/c" }] },
];

describe("buildRows", () => {
  it("puts each repository row before its PRs, and marks the open worktree", () => {
    const rows = buildRows(groups, "/w/a");
    expect(rows.map((r) => (r.kind === "repo" ? `[${r.label}] ${r.tooltip}` : `${r.label} ${r.state} ${r.path}${r.current ? " *" : ""}`))).toEqual([
      "[web] o/web",
      "PR 2 draft /w/b",
      "PR 1 open /w/a *",
      "[app] ghe.example.com/acme/app",
      "PR 3 open /w/c",
    ]);
    const first = rows[1]!;
    expect(first.kind === "pr" && first.parentKey).toBe(rows[0]!.key);
    expect(first.kind === "pr" && first.url).toBe("https://github.com/o/web/pull/2");
  });

  it("explains a PR row in its tooltip", () => {
    const row = buildRows(groups, undefined)[1]!;
    expect(row.tooltip).toBe("PR 2\n#2（Draft）\nブランチ: me/b2\nworktree: /w/b");
  });

  it("hides the PRs of a collapsed repository", () => {
    const rows = buildRows(groups, undefined, new Set(["github.com/o/web"]));
    expect(rows.map((r) => r.label)).toEqual(["web", "app", "PR 3"]);
    expect(rows[0]!.kind === "repo" && rows[0]!.expanded).toBe(false);
  });
});
