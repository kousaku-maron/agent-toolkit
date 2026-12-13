import { execFileSync } from "node:child_process";
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { claudeArgs, cleanEnv, EFFORT_LEVELS, parseEffort, runClaude, titleInput } from "../../src/claude";

const request = { key: "k", firstPrompt: "ログインを直して", lastReply: "直しました" };

function fakeClaude(body: string): { path: string; dir: string } {
  const dir = mkdtempSync(join(tmpdir(), "fake-claude-"));
  const path = join(dir, "claude");
  writeFileSync(path, `#!/bin/sh\n${body}\n`);
  chmodSync(path, 0o755);
  return { path, dir };
}

describe("claudeArgs", () => {
  it("is a one-shot, tool-less, unsaved Haiku call with our system prompt", () => {
    const args = claudeArgs("PROMPT");
    expect(args).toEqual(expect.arrayContaining(["-p", "--no-session-persistence", "--restricted", "--strict-mcp-config", "--disable-slash-commands"]));
    expect(args[args.indexOf("--model") + 1]).toBe("haiku");
    expect(args[args.indexOf("--tools") + 1]).toBe("");
    expect(args[args.indexOf("--system-prompt") + 1]).toBe("PROMPT");
  });
});

describe("model and effort", () => {
  it("passes the model as is and --effort only when set", () => {
    const args = claudeArgs("P", { model: "claude-sonnet-5-5", effort: "low" });
    expect(args[args.indexOf("--model") + 1]).toBe("claude-sonnet-5-5");
    expect(args[args.indexOf("--effort") + 1]).toBe("low");
    expect(claudeArgs("P", { model: "haiku", effort: undefined })).not.toContain("--effort");
    expect(claudeArgs("P", { model: "  ", effort: undefined })[2]).toBe("haiku");
  });

  it("defaults to Haiku with effort low, in code and in package.json", () => {
    const args = claudeArgs("P");
    expect(args.slice(0, 5)).toEqual(["-p", "--model", "haiku", "--effort", "low"]);
    const props = JSON.parse(readFileSync(join(__dirname, "..", "..", "package.json"), "utf8")).contributes.configuration.properties;
    expect(props["orcaBuild.titleModel"].default).toBe("haiku");
    expect(props["orcaBuild.titleEffort"].default).toBe("low");
    // "default" stays selectable: it passes no --effort.
    expect(props["orcaBuild.titleEffort"].enum).toContain("default");
  });

  it("accepts only the levels claude --effort knows; default means none", () => {
    expect(EFFORT_LEVELS).toEqual(["low", "medium", "high", "xhigh", "max"]);
    expect(parseEffort("xhigh")).toBe("xhigh");
    expect(parseEffort("default")).toBeUndefined();
    expect(parseEffort("turbo")).toBeUndefined();
  });

  it("matches the effort values in package.json", () => {
    const manifest = JSON.parse(readFileSync(join(__dirname, "..", "..", "package.json"), "utf8"));
    expect(manifest.contributes.configuration.properties["orcaBuild.titleEffort"].enum).toEqual(["default", ...EFFORT_LEVELS]);
  });

  it("sends the chosen model and effort to the real process", async () => {
    const { path, dir } = fakeClaude(`echo "$@" > "$(dirname "$0")/args"; cat > /dev/null; echo t`);
    await runClaude(path, "P", request, { model: "sonnet", effort: "high" });
    expect(readFileSync(join(dir, "args"), "utf8")).toMatch(/--model sonnet --effort high /);
  });
});

describe("cleanEnv", () => {
  it("drops Orca's and Claude Code's variables but keeps the login location", () => {
    expect(
      cleanEnv({ HOME: "/h", PATH: "/p", ORCA_AGENT_SESSION_ID: "x", CLAUDECODE: "1", CLAUDE_CODE_SESSION_ID: "y", CLAUDE_CONFIG_DIR: "/c" }),
    ).toEqual({ HOME: "/h", PATH: "/p", CLAUDE_CONFIG_DIR: "/c" });
  });
});

describe("titleInput", () => {
  it("cuts long prompts and leaves out a missing last reply", () => {
    const input = titleInput({ key: "k", firstPrompt: "あ".repeat(5000), lastReply: undefined });
    expect(input.length).toBeLessThan(2200);
    expect(input).not.toContain("Last reply");
    expect(titleInput(request)).toBe("First request:\nログインを直して\n\nLast reply:\n直しました");
    expect(titleInput({ ...request, lastReply: undefined })).toBe("First request:\nログインを直して");
  });
});

describe("runClaude", () => {
  it("sends the request on stdin from an empty folder and returns stdout", async () => {
    const { path, dir } = fakeClaude(`pwd > "$(dirname "$0")/cwd"; ls -A > "$(dirname "$0")/ls"; cat > "$(dirname "$0")/stdin"; echo "ログイン修正"`);
    expect(await runClaude(path, "PROMPT", request)).toBe("ログイン修正\n");
    expect(readFileSync(join(dir, "stdin"), "utf8")).toContain("ログインを直して");
    expect(readFileSync(join(dir, "ls"), "utf8")).toBe("");
    const cwd = readFileSync(join(dir, "cwd"), "utf8").trim();
    expect(cwd).toMatch(/orca-build-title-/);
    expect(existsSync(cwd)).toBe(false);
  });

  it("rejects on a non-zero exit", async () => {
    const { path } = fakeClaude(`echo "not logged in" >&2; exit 3`);
    await expect(runClaude(path, "P", request)).rejects.toThrow(/exited with code 3.*not logged in/);
  });

  it("kills the whole process group on timeout", async () => {
    const { path, dir } = fakeClaude(`sleep 30 & echo $! > "$(dirname "$0")/child"; wait`);
    await expect(runClaude(path, "P", request, undefined, 500)).rejects.toThrow(/did not finish within/);
    await new Promise((r) => setTimeout(r, 200));
    const child = readFileSync(join(dir, "child"), "utf8").trim();
    expect(() => execFileSync("kill", ["-0", child], { stdio: "ignore" })).toThrow();
  });
});
