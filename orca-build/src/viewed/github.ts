// The branch's pull request on GitHub and each file's "Viewed", through the gh CLI. No `vscode` import,
// so unit tests cover the parsers.
import { execFile } from "node:child_process";

export type FileViewedState = "VIEWED" | "UNVIEWED" | "DISMISSED";

export interface PullRequest {
  /** GraphQL node ID, for the mutations. */
  readonly id: string;
  /** github.com, or a GitHub Enterprise host. */
  readonly host: string;
  readonly owner: string;
  readonly repo: string;
  readonly number: number;
}

export interface GitHub {
  /** Current branch name at root (git, local; used to know when to look the PR up again). */
  head(root: string): Promise<string>;
  /** The PR of the branch at root, or undefined when the branch has none. Throws for gh missing / not logged in / network. */
  pullRequest(root: string): Promise<PullRequest | undefined>;
  /** Every file of the PR → its viewerViewedState. */
  files(root: string, pr: PullRequest): Promise<ReadonlyMap<string, FileViewedState>>;
  /** markFileAsViewed / unmarkFileAsViewed for each path. */
  setViewed(root: string, pr: PullRequest, paths: readonly string[], viewed: boolean): Promise<void>;
}

const FILES_QUERY = `query($owner: String!, $repo: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      files(first: 100, after: $endCursor) {
        nodes { path viewerViewedState }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}`;

const FILES_JQ = '.data.repository.pullRequest.files.nodes[] | "\\(.viewerViewedState)\\t\\(.path)"';

const mutation = (name: "markFileAsViewed" | "unmarkFileAsViewed") =>
  `mutation($id: ID!, $path: String!) { ${name}(input: { pullRequestId: $id, path: $path }) { clientMutationId } }`;

/** gh's message when the branch has no PR. */
export function isNoPullRequest(stderr: string): boolean {
  return /no pull requests found/i.test(stderr);
}

/** `https://<host>/<owner>/<repo>/pull/<number>` → its parts. */
export function parsePullRequestUrl(url: string): Omit<PullRequest, "id"> | undefined {
  const match = /^https?:\/\/([^/]+)\/([^/]+)\/([^/]+)\/pull\/(\d+)\/?$/.exec(url.trim());
  if (!match) return undefined;
  const [, host = "", owner = "", repo = "", number = ""] = match;
  return { host, owner, repo, number: Number(number) };
}

/** The output of `gh pr view --json id,number,url`. */
export function parsePullRequest(output: string): PullRequest {
  const json = JSON.parse(output) as { id?: unknown; url?: unknown };
  const parts = typeof json.url === "string" ? parsePullRequestUrl(json.url) : undefined;
  if (typeof json.id !== "string" || !parts) throw new Error(`unexpected gh pr view output: ${output.trim().slice(0, 200)}`);
  return { id: json.id, ...parts };
}

const STATES: ReadonlySet<string> = new Set<FileViewedState>(["VIEWED", "UNVIEWED", "DISMISSED"]);

/** Lines of `STATE\tpath`, as the files query's --jq prints them. */
export function parseFiles(output: string): Map<string, FileViewedState> {
  const files = new Map<string, FileViewedState>();
  for (const line of output.split("\n")) {
    const tab = line.indexOf("\t");
    const state = line.slice(0, tab);
    const path = line.slice(tab + 1);
    if (tab > 0 && path && STATES.has(state)) files.set(path, state as FileViewedState);
  }
  return files;
}

class CommandError extends Error {
  constructor(
    message: string,
    readonly stderr: string,
  ) {
    super(message);
  }
}

function run(command: string, args: readonly string[], cwd: string): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(command, args, { cwd, timeout: 30_000, maxBuffer: 64 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (!error) return resolve(stdout);
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return reject(new CommandError(`${command} not found`, ""));
      // gh's first line says what went wrong; the rest is advice.
      const first = stderr.trim().split("\n")[0]?.trim();
      reject(new CommandError(first || error.message, stderr));
    });
  });
}

export function ghGitHub(ghPath: () => string): GitHub {
  const gh = (root: string, args: readonly string[]) => run(ghPath(), args, root);
  const api = (root: string, pr: PullRequest, args: readonly string[]) =>
    gh(root, ["api", "graphql", "--hostname", pr.host, ...args]);
  return {
    head: async (root) =>
      (await run("git", ["-c", "core.fsmonitor=false", "rev-parse", "--abbrev-ref", "HEAD"], root)).trim(),
    pullRequest: async (root) => {
      try {
        return parsePullRequest(await gh(root, ["pr", "view", "--json", "id,number,url"]));
      } catch (error) {
        if (error instanceof CommandError && isNoPullRequest(error.stderr)) return undefined;
        throw error;
      }
    },
    files: async (root, pr) =>
      parseFiles(
        await api(root, pr, [
          "--paginate",
          "-f", `owner=${pr.owner}`,
          "-f", `repo=${pr.repo}`,
          "-F", `number=${pr.number}`,
          "-f", `query=${FILES_QUERY}`,
          "--jq", FILES_JQ,
        ]),
      ),
    setViewed: async (root, pr, paths, viewed) => {
      const query = mutation(viewed ? "markFileAsViewed" : "unmarkFileAsViewed");
      for (const path of paths) await api(root, pr, ["-f", `id=${pr.id}`, "-f", `path=${path}`, "-f", `query=${query}`]);
    },
  };
}
