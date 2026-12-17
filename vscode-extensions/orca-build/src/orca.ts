// Runs the `orca` CLI. No `vscode` import.
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { buildTree, parseRepoList, parseWorktrees, type RepoNode } from "./model";
import { UI } from "./ui-text";

/** `orca` could not be started at all (not installed / wrong path). */
export class OrcaNotFoundError extends Error {
  constructor(readonly command: string) {
    super(UI.orcaCommandMissing(command));
  }
}

const DEFAULT_COMMAND = "orca";
// Where the Orca app installs its CLI. The VS Code server started by a tunnel
// often has a minimal PATH without it, so the default setting also tries here.
const INSTALLED_CLI = join(homedir(), ".config", "orca", "cli", "bin", "orca");

export function expandHome(command: string): string {
  return command === "~" || command.startsWith("~/") ? join(homedir(), command.slice(1)) : command;
}

function run(command: string, args: string[]): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(command, args, { timeout: 20_000, maxBuffer: 32 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (!error) return resolve(stdout);
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return reject(new OrcaNotFoundError(command));
      // Orca prints a JSON error envelope on stdout even when it exits non-zero.
      if (stdout.trim().startsWith("{")) return resolve(stdout);
      reject(new Error(UI.orcaFailed(args.join(" "), (stderr || error.message).trim())));
    });
  });
}

export class OrcaCli {
  constructor(private readonly configured: string) {}

  private async runWithFallback(args: string[]): Promise<string> {
    const command = expandHome(this.configured.trim() || DEFAULT_COMMAND);
    try {
      return await run(command, args);
    } catch (error) {
      if (error instanceof OrcaNotFoundError && command === DEFAULT_COMMAND && existsSync(INSTALLED_CLI)) {
        return run(INSTALLED_CLI, args);
      }
      throw error;
    }
  }

  async loadTree(): Promise<RepoNode[]> {
    const [repos, worktrees] = await Promise.all([
      this.runWithFallback(["repo", "list", "--json"]),
      // ps caps its page by default; ask for all rows so no worktree goes missing.
      this.runWithFallback(["worktree", "ps", "--json", "--limit", "1000"]),
    ]);
    return buildTree(parseRepoList(repos), parseWorktrees(worktrees));
  }
}
