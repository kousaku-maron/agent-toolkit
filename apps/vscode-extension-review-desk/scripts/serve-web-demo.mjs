// Serves VS Code for the Web with the built extension and made-up Orca and GitHub data, for screen captures.
// Everything lives in a new temporary folder: the CLI data folder too, so the owner's tunnel is never touched.
// Run `npm run build` first. Prints the URL and the server's PID; stop it with `kill <PID>`.
import { execFileSync, spawn } from "node:child_process";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const port = process.argv[2] ?? "8137";
const cli = join(root, ".vscode-test", "vscode-linux-x64-1.151.0", "bin", "code-tunnel");
if (!existsSync(join(root, "dist", "extension.js"))) throw new Error("run `npm run build` first");
if (!existsSync(cli)) throw new Error(`no VS Code CLI at ${cli}: run \`npm run test:integration\` once to download it`);

const sandbox = mkdtempSync(join(tmpdir(), "review-desk-demo-"));
const git = (cwd, ...args) =>
  execFileSync("git", ["-c", "user.name=demo", "-c", "user.email=demo@example.com", ...args], { cwd, stdio: "ignore" });

function clone(path, remote) {
  mkdirSync(path, { recursive: true });
  git(path, "init", "-q", "-b", "main");
  writeFileSync(join(path, "README.md"), `# ${remote}\n`);
  git(path, "add", ".");
  git(path, "commit", "-q", "-m", "init");
  git(path, "remote", "add", "origin", `https://github.com/${remote}.git`);
}

// A pstack wrapper around the team repository, with three worktrees; one branch has no PR.
const wrapper = join(sandbox, "workspace", "sample-app-wrapped");
const app = join(wrapper, "sample-app");
clone(app, "example-org/sample-app");
writeFileSync(join(wrapper, ".pstack-wrapper"), "target_repo=sample-app\n");
for (const [folder, branch] of [
  ["payment-tests", "feature/payment-tests"],
  ["search-filter", "feature/search-filter"],
  ["old-spike", "spike/old-idea"],
]) {
  git(app, "worktree", "add", "-q", "-b", branch, join(wrapper, "worktrees", folder));
}

// An Orca repository with one worktree that has a PR.
const docs = join(sandbox, "workspace", "docs-site");
clone(docs, "example-user/docs-site");
const darkMode = join(sandbox, "orca", "workspaces", "docs-site", "dark-mode");
git(docs, "worktree", "add", "-q", "-b", "feature/dark-mode", darkMode);

const ok = (result) => JSON.stringify({ id: "demo", ok: true, result });
writeFileSync(
  join(sandbox, "repo-list.json"),
  ok({
    repos: [
      { id: "repo-docs", path: docs, displayName: "docs-site", kind: "git" },
      { id: "repo-wrapped", path: wrapper, displayName: "sample-app-wrapped", kind: "git" },
    ],
  }),
);
const row = (repoId, path, branch, isMainWorktree) => ({
  workspaceKind: "git",
  worktreeId: `${repoId}::${path}`,
  repoId,
  hostId: "local",
  path,
  branch: `refs/heads/${branch}`,
  isArchived: false,
  isMainWorktree,
});
writeFileSync(
  join(sandbox, "worktree-ps.json"),
  ok({ worktrees: [row("repo-docs", docs, "main", true), row("repo-docs", darkMode, "feature/dark-mode", false), row("repo-wrapped", wrapper, "main", true)] }),
);

const pr = (repo, number, title, branch, isDraft, day) => ({
  number,
  title,
  url: `https://github.com/${repo}/pull/${number}`,
  isDraft,
  createdAt: `2026-12-${day}T09:00:00Z`,
  headRefName: branch,
  repository: { nameWithOwner: repo },
  headRepository: { nameWithOwner: repo },
});
writeFileSync(
  join(sandbox, "open-prs.json"),
  JSON.stringify({
    data: {
      viewer: {
        pullRequests: {
          nodes: [
            pr("example-org/sample-app", 42, "Filter search results by tag", "feature/search-filter", true, "16"),
            pr("example-user/docs-site", 7, "Add a dark mode to the docs", "feature/dark-mode", false, "15"),
            pr("example-org/sample-app", 41, "Prepare the payment tests", "feature/payment-tests", false, "14"),
            pr("example-org/sample-app", 39, "A PR with no worktree here", "feature/elsewhere", false, "10"),
          ],
        },
      },
    },
  }),
);

const bin = join(sandbox, "bin");
mkdirSync(bin);
const orca = join(bin, "orca");
writeFileSync(orca, `#!/bin/sh\ncase "$1" in repo) cat "${sandbox}/repo-list.json";; worktree) cat "${sandbox}/worktree-ps.json";; esac\n`);
writeFileSync(
  join(bin, "gh"),
  `#!/bin/sh
case "$1" in
  repo)
    remote=$(git remote get-url origin) || exit 1
    name=\${remote#https://github.com/}; name=\${name%.git}
    echo "{\\"name\\":\\"\${name#*/}\\",\\"owner\\":{\\"login\\":\\"\${name%%/*}\\"},\\"url\\":\\"https://github.com/\${name}\\"}";;
  api) cat "${sandbox}/open-prs.json";;
  *) exit 1;;
esac
`,
);
for (const f of ["orca", "gh"]) chmodSync(join(bin, f), 0o755);

const server = join(sandbox, "server");
const extension = join(server, "extensions", "kousaku-maron.review-desk-0.1.0");
for (const f of ["package.json", "dist", "resources", "README.md"]) cpSync(join(root, f), join(extension, f), { recursive: true });
mkdirSync(join(server, "data", "Machine"), { recursive: true });
writeFileSync(
  join(server, "data", "Machine", "settings.json"),
  JSON.stringify({ "reviewDesk.orcaPath": orca, "security.workspace.trust.enabled": false, "workbench.startupEditor": "none" }),
);

const child = spawn(
  cli,
  ["serve-web", "--port", port, "--without-connection-token", "--accept-server-license-terms", "--server-data-dir", server, "--default-folder", docs],
  {
    detached: true,
    stdio: ["ignore", "ignore", "ignore"],
    env: { ...process.env, PATH: `${bin}:${process.env.PATH}`, VSCODE_CLI_DATA_DIR: join(sandbox, "cli") },
  },
);
child.unref();
console.log(JSON.stringify({ url: `http://localhost:${port}/`, pid: child.pid, sandbox, darkMode }));
