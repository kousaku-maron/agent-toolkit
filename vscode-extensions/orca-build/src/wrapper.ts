// pstack wrappers: an Orca repo whose real checkout lives in a subfolder
// (`.pstack-wrapper` → `target_repo=<name>`), with git worktrees Orca does not
// know about. Adds those worktrees (the checkout included) to the wrapper repo. No `vscode` import.
import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import type { RepoNode } from "./model";

/** Reads `target_repo=<name>` from a `.pstack-wrapper` file. */
export function parsePstackWrapper(text: string): string | undefined {
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*target_repo\s*=\s*(.+?)\s*$/.exec(line);
    if (m?.[1]) return m[1];
  }
  return undefined;
}

export interface GitWorktree {
  readonly path: string;
  /** Short branch name, or undefined when detached. */
  readonly branch: string | undefined;
  readonly prunable: boolean;
}

/** Parses `git worktree list --porcelain`. */
export function parseWorktreePorcelain(text: string): GitWorktree[] {
  const result: GitWorktree[] = [];
  for (const block of text.split(/\n\s*\n/)) {
    const fields = new Map<string, string>();
    for (const line of block.split("\n")) {
      const i = line.indexOf(" ");
      if (line) fields.set(i < 0 ? line : line.slice(0, i), i < 0 ? "" : line.slice(i + 1));
    }
    const path = fields.get("worktree");
    if (!path) continue;
    result.push({
      path,
      branch: fields.get("branch")?.replace(/^refs\/heads\//, ""),
      prunable: fields.has("prunable"),
    });
  }
  return result;
}

function git(cwd: string, args: string[]): Promise<string> {
  return new Promise((resolvePromise, reject) => {
    // core.fsmonitor=false: never run a hook command configured in the repo.
    execFile("git", ["-c", "core.fsmonitor=false", "-C", cwd, ...args], { timeout: 10_000 }, (error, stdout) =>
      error ? reject(error) : resolvePromise(stdout),
    );
  });
}

async function readTarget(repoPath: string): Promise<string | undefined> {
  try {
    return parsePstackWrapper(await readFile(join(repoPath, ".pstack-wrapper"), "utf8"));
  } catch {
    return undefined;
  }
}

/**
 * Adds the worktrees of each pstack wrapper's real checkout to the wrapper
 * repo. `overrides` maps a repo path to its real checkout folder (absolute, or
 * relative to the repo) for repos without a `.pstack-wrapper` file.
 */
export async function addWrappedWorktrees(
  nodes: readonly RepoNode[],
  overrides: Readonly<Record<string, string>>,
): Promise<RepoNode[]> {
  return Promise.all(
    nodes.map(async (node) => {
      const target = overrides[node.repo.path] ?? (await readTarget(node.repo.path));
      if (!target) return node;
      const checkout = resolve(node.repo.path, target);
      const listed = await git(checkout, ["worktree", "list", "--porcelain"]).then(parseWorktreePorcelain, () => []);
      const known = new Set(node.worktrees.map((w) => resolve(w.path)));
      const extra = listed
        .filter((w) => !w.prunable && !known.has(resolve(w.path)))
        .map(({ path, branch }) => ({ path, branch }));
      return { ...node, worktrees: [...node.worktrees, ...extra] };
    }),
  );
}
