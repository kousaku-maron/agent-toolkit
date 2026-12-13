// Runs the logged-in `claude` CLI once, non-interactively, to make a title.
// No `vscode` import.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import type { TitleRequest } from "./model";
import { expandHome } from "./orca";

/** A title call that takes longer than this is killed. */
export const CLAUDE_TIMEOUT_MS = 60_000;

const INSTALLED_CLAUDE = join(homedir(), ".local", "bin", "claude");

/** Prompt and reply are cut to this many characters before they are sent. */
const INPUT_MAX = 2000;

const clip = (text: string) => (text.length > INPUT_MAX ? `${text.slice(0, INPUT_MAX)}…` : text);

/** The request, then the last reply when there is one. */
export function titleInput(request: TitleRequest): string {
  const reply = request.lastReply === undefined ? [] : ["", "Last reply:", clip(request.lastReply)];
  return ["First request:", clip(request.firstPrompt), ...reply].join("\n");
}

/**
 * Arguments for an isolated, one-shot call:
 * - `-p` with `--no-session-persistence`: nothing is saved, so it never shows up as a session to resume
 * - `--restricted` and `--tools ""`: ignores user/project/local settings (so no hooks or plugins
 *   from them), and gives the model no tools at all
 * - `--strict-mcp-config` and `--disable-slash-commands`: no MCP servers, no skills
 * - `--system-prompt`: the prompt from prompts/session-title.md replaces the default one
 * `--bare` would be tighter, but it only accepts an API key, not the logged-in account.
 */
/** Values `claude --effort` accepts (claude 2.1.333). */
export const EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"] as const;
export type EffortLevel = (typeof EFFORT_LEVELS)[number];

export interface TitleModelOptions {
  /** Passed to `--model` as is: an alias (`haiku`, `sonnet`) or a full model name. */
  readonly model: string;
  /** Passed to `--effort`; undefined leaves it to claude. */
  readonly effort: EffortLevel | undefined;
}

/** Defaults of orcaBuild.titleModel / titleEffort: Haiku with low effort (a title is short). */
export const DEFAULT_TITLE_MODEL: TitleModelOptions = { model: "haiku", effort: "low" };

/** Reads orcaBuild.titleEffort: one of EFFORT_LEVELS, anything else (incl. "default") means "do not pass". */
export function parseEffort(value: unknown): EffortLevel | undefined {
  return EFFORT_LEVELS.find((level) => level === value);
}

export function claudeArgs(systemPrompt: string, options: TitleModelOptions = DEFAULT_TITLE_MODEL): string[] {
  return [
    "-p",
    "--model",
    options.model.trim() || DEFAULT_TITLE_MODEL.model,
    ...(options.effort ? ["--effort", options.effort] : []),
    "--no-session-persistence",
    "--restricted",
    "--tools",
    "",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--output-format",
    "text",
    "--system-prompt",
    systemPrompt,
  ];
}

/**
 * The environment without Orca's and Claude Code's own variables, so the call
 * never attaches to the Orca session or Claude Code session that started VS Code.
 * CLAUDE_CONFIG_DIR stays: it says where the login lives.
 */
export function cleanEnv(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  return Object.fromEntries(
    Object.entries(env).filter(([k]) => k === "CLAUDE_CONFIG_DIR" || !/^(ORCA_|CLAUDE)/.test(k)),
  );
}

function resolveCommand(configured: string): string {
  const command = expandHome(configured.trim() || "claude");
  return command === "claude" && !onPath("claude") && existsSync(INSTALLED_CLAUDE) ? INSTALLED_CLAUDE : command;
}

function onPath(name: string): boolean {
  return (process.env.PATH ?? "").split(":").some((dir) => dir && existsSync(join(dir, name)));
}

/**
 * Runs claude in a fresh empty folder with the request on stdin. The process
 * group is killed when it ends or times out, so nothing is left running.
 */
export async function runClaude(
  configured: string,
  systemPrompt: string,
  request: TitleRequest,
  options: TitleModelOptions = DEFAULT_TITLE_MODEL,
  timeoutMs = CLAUDE_TIMEOUT_MS,
): Promise<string> {
  const cwd = await mkdtemp(join(tmpdir(), "orca-build-title-"));
  try {
    return await new Promise<string>((resolve, reject) => {
      const child = spawn(resolveCommand(configured), claudeArgs(systemPrompt, options), {
        cwd,
        env: cleanEnv(process.env),
        stdio: ["pipe", "pipe", "pipe"],
        detached: true,
      });
      const killGroup = () => {
        try {
          if (child.pid) process.kill(-child.pid, "SIGKILL");
        } catch {
          // Already gone.
        }
      };
      let stdout = "";
      let stderr = "";
      const timer = setTimeout(() => {
        killGroup();
        reject(new Error(`claude did not finish within ${timeoutMs / 1000} seconds`));
      }, timeoutMs);
      child.stdout.on("data", (d) => (stdout += d));
      child.stderr.on("data", (d) => (stderr += d));
      child.on("error", (error) => {
        clearTimeout(timer);
        reject(error);
      });
      child.on("close", (code) => {
        clearTimeout(timer);
        killGroup();
        if (code === 0) resolve(stdout);
        else reject(new Error(`claude exited with code ${code}: ${stderr.trim().slice(0, 300)}`));
      });
      // A claude that exits without reading stdin (e.g. not logged in) must not crash the host; the exit code reports it.
      child.stdin.on("error", () => undefined);
      child.stdin.end(titleInput(request));
    });
  } finally {
    await rm(cwd, { recursive: true, force: true });
  }
}
