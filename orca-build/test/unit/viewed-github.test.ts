import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ghGitHub, isNoPullRequest, parseFiles, parsePullRequest, parsePullRequestUrl } from "../../src/viewed/github";

describe("gh output", () => {
  it("reads the PR from gh pr view, on github.com and on an Enterprise host", () => {
    expect(parsePullRequest('{"id":"PR_kwDO","number":12,"url":"https://github.com/acme/app/pull/12"}\n')).toEqual({
      id: "PR_kwDO",
      host: "github.com",
      owner: "acme",
      repo: "app",
      number: 12,
    });
    expect(parsePullRequestUrl("https://ghe.example.com/team/svc/pull/3")).toEqual({ host: "ghe.example.com", owner: "team", repo: "svc", number: 3 });
    expect(parsePullRequestUrl("https://github.com/acme/app/issues/12")).toBeUndefined();
    expect(() => parsePullRequest('{"number":12}')).toThrow();
  });

  it("tells a branch without a PR from other failures", () => {
    expect(isNoPullRequest('no pull requests found for branch "feature"\n')).toBe(true);
    expect(isNoPullRequest("error connecting to api.github.com")).toBe(false);
    expect(isNoPullRequest("To get started with GitHub CLI, please run:  gh auth login")).toBe(false);
  });

  it("reads each file's Viewed state, across pages, keeping paths with spaces and tabs", () => {
    const out = "VIEWED\tsrc/a.ts\nUNVIEWED\tdocs/with space.md\nDISMISSED\tweird\tname\n\nVIEWED\tpage2/b.ts\n";
    expect([...parseFiles(out)]).toEqual([
      ["src/a.ts", "VIEWED"],
      ["docs/with space.md", "UNVIEWED"],
      ["weird\tname", "DISMISSED"],
      ["page2/b.ts", "VIEWED"],
    ]);
    expect(parseFiles("NOPE\tx\nnot a line\n").size).toBe(0);
  });
});

describe("ghGitHub", () => {
  /** A gh that appends its arguments to a log and prints `stdout`, or fails with `stderr`. */
  function fakeGh(behavior: { stdout?: string; stderr?: string }) {
    const dir = mkdtempSync(join(tmpdir(), "orca-build-gh-"));
    const log = join(dir, "calls.jsonl");
    const gh = join(dir, "gh");
    writeFileSync(
      gh,
      [
        "#!/usr/bin/env node",
        `require("fs").appendFileSync(${JSON.stringify(log)}, JSON.stringify(process.argv.slice(2)) + "\\n");`,
        behavior.stderr
          ? `process.stderr.write(${JSON.stringify(behavior.stderr)}); process.exit(1);`
          : `process.stdout.write(${JSON.stringify(behavior.stdout ?? "")});`,
      ].join("\n"),
    );
    chmodSync(gh, 0o755);
    const calls = () => readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l) as string[]);
    return { github: ghGitHub(() => gh), calls, dir };
  }
  const pr = { id: "PR_1", host: "ghe.example.com", owner: "acme", repo: "app", number: 7 };

  it("passes paths as variables, never inside the query", async () => {
    const { github, calls, dir } = fakeGh({ stdout: "{}" });
    await github.setViewed(dir, pr, ['a "quoted" } path.ts', "b.ts"], true);
    await github.setViewed(dir, pr, ["b.ts"], false);
    const [first, second, third] = calls();
    expect(first).toEqual(expect.arrayContaining(["api", "graphql", "--hostname", "ghe.example.com", "id=PR_1", 'path=a "quoted" } path.ts']));
    expect(second).toContain("path=b.ts");
    const query = (args: string[] | undefined) => args?.find((a) => a.startsWith("query=")) ?? "";
    expect(query(first)).toContain("markFileAsViewed(input: { pullRequestId: $id, path: $path })");
    expect(query(first)).not.toContain("quoted");
    expect(query(third)).toContain("unmarkFileAsViewed");
  });

  it("asks for every page of the PR's files", async () => {
    const { github, calls, dir } = fakeGh({ stdout: "VIEWED\ta.ts\nUNVIEWED\tb.ts\n" });
    expect([...(await github.files(dir, pr))]).toEqual([["a.ts", "VIEWED"], ["b.ts", "UNVIEWED"]]);
    expect(calls()[0]).toEqual(expect.arrayContaining(["--paginate", "owner=acme", "repo=app", "number=7"]));
  });

  it("answers undefined for a branch without a PR and throws gh's first line otherwise", async () => {
    expect(await fakeGh({ stderr: 'no pull requests found for branch "x"\n' }).github.pullRequest(tmpdir())).toBeUndefined();
    await expect(fakeGh({ stderr: "error connecting to api.github.com\ncheck your internet connection\n" }).github.pullRequest(tmpdir())).rejects.toThrow(
      /^error connecting to api.github.com$/,
    );
    await expect(ghGitHub(() => "/nonexistent/gh").pullRequest(tmpdir())).rejects.toThrow("/nonexistent/gh not found");
  });
});
