// Pure logic: parse `orca … --json` output into the repos and the worktrees on this machine.
// Nothing here imports `vscode`, so it runs under plain unit tests.
import { UI } from "./ui-text";

export interface Repo {
  readonly id: string;
  readonly name: string;
  readonly path: string;
}

/** A checkout whose branch can have a PR. */
export interface Worktree {
  readonly path: string;
  /** Short branch name; undefined when detached. */
  readonly branch: string | undefined;
}

export interface RepoNode {
  readonly repo: Repo;
  readonly worktrees: readonly Worktree[];
}

export class OrcaOutputError extends Error {}

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(obj: Json, key: string): string | undefined {
  const v = obj[key];
  return typeof v === "string" ? v : undefined;
}

/** Unwraps Orca's `{ ok, result }` envelope and returns `result[key]` as an array. */
function unwrapList(text: string, key: string): unknown[] {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new OrcaOutputError(UI.orcaNotJson);
  }
  if (!isObject(parsed)) {
    throw new OrcaOutputError(UI.orcaBadShape);
  }
  if (parsed.ok === false) {
    const err = parsed.error;
    const message = isObject(err) ? str(err, "message") : typeof err === "string" ? err : undefined;
    throw new OrcaOutputError(UI.orcaError(message));
  }
  const result = parsed.result;
  const list = isObject(result) ? result[key] : undefined;
  if (!Array.isArray(list)) {
    throw new OrcaOutputError(UI.orcaMissingKey(key));
  }
  return list;
}

/** Parses `orca repo list --json`. Entries without an id or path are skipped. */
export function parseRepoList(text: string): Repo[] {
  const repos: Repo[] = [];
  for (const raw of unwrapList(text, "repos")) {
    if (!isObject(raw)) continue;
    const id = str(raw, "id");
    const path = str(raw, "path");
    if (!id || !path) continue;
    const name = str(raw, "displayName") || path.split("/").filter(Boolean).pop() || id;
    repos.push({ id, name, path });
  }
  return repos;
}

export interface OrcaWorktree extends Worktree {
  readonly repoId: string;
}

/**
 * Parses `orca worktree ps --json` into the git worktrees of repos on this
 * machine, main checkouts included. Archived ones and Bot homes are left out.
 */
export function parseWorktrees(text: string): OrcaWorktree[] {
  const worktrees: OrcaWorktree[] = [];
  for (const raw of unwrapList(text, "worktrees")) {
    if (!isObject(raw)) continue;
    if (raw.workspaceKind !== "git") continue;
    if (raw.botHome === true || raw.isArchived === true) continue;
    const hostId = str(raw, "hostId");
    if (hostId !== undefined && hostId !== "local") continue;
    const repoId = str(raw, "repoId");
    const path = str(raw, "path");
    if (!repoId || !path) continue;
    const branch = str(raw, "branch")?.replace(/^refs\/heads\//, "");
    worktrees.push({ repoId, path, branch: branch || undefined });
  }
  return worktrees;
}

/** Nests worktrees under their repo. Repos and worktrees keep Orca's order. */
export function buildTree(repos: readonly Repo[], worktrees: readonly OrcaWorktree[]): RepoNode[] {
  return repos.map((repo) => ({
    repo,
    worktrees: worktrees.filter((w) => w.repoId === repo.id).map(({ path, branch }) => ({ path, branch })),
  }));
}
