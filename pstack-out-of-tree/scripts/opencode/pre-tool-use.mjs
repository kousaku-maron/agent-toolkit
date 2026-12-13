// OpenCode 2 plugin that runs scripts/agent-hooks/pre-tool-use, the PreToolUse
// gate of Claude Code and Codex, before each tool call. A wrapper loads it from
// .opencode/plugins/pstack-out-of-tree.js. This file only turns OpenCode's
// event into the Claude Code payload the gate reads; the gate judges.
//   shell             {tool: "shell", input: {command, workdir}}
//   an MCP tool       {tool: "<server>_<tool>", info: {name, options: {namespace}},
//                      input: <the tool's arguments>}, also when Code Mode's
//                      execute calls it
// A gate that asks becomes a deny: an OpenCode plugin cannot ask the user.
import { spawn } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const GATE = join(dirname(fileURLToPath(import.meta.url)), "..", "agent-hooks", "pre-tool-use");
// The 600 seconds the Claude Code and Antigravity hook entries give the gate.
const GATE_TIMEOUT_MS = Number(process.env.PSTACK_OUT_OF_TREE_GATE_TIMEOUT_MS) || 600_000;

// The Claude Code payload for an OpenCode event, or null for a tool the gate
// does not judge.
export function claudePayload(event, directory) {
  const input = event.input ?? {};
  if (event.tool === "shell") {
    return { tool_name: "Bash", tool_input: { command: String(input.command ?? "") }, cwd: resolve(directory, input.workdir ?? ".") };
  }
  const namespace = event.info?.options?.namespace;
  if (namespace && event.info?.name) {
    return { tool_name: `mcp__${namespace}__${event.info.name}`, tool_input: input, cwd: directory };
  }
  return null;
}

function runGate(payload, directory) {
  return new Promise((resolveRun) => {
    const child = spawn(GATE, ["opencode"], { cwd: directory, stdio: ["pipe", "pipe", "pipe"], timeout: GATE_TIMEOUT_MS });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => (stdout += chunk));
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", (error) => resolveRun({ code: -1, stdout, stderr: error.message }));
    child.on("close", (code) => resolveRun({ code, stdout, stderr }));
    // A gate that exits before it reads stdin is judged by its exit code.
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(payload));
  });
}

// Throws with the gate's reason when the gate denies.
export async function gate(event, directory) {
  const payload = claudePayload(event, directory);
  if (!payload) return;
  const { code, stdout, stderr } = await runGate(payload, directory);
  if (code !== 0) {
    throw new Error(`BLOCKED: the pstack-out-of-tree pre-tool-use gate did not finish (${stderr.trim() || (code === null ? "timed out" : `exit ${code}`)}); reinstall pstack-out-of-tree if it keeps failing.`);
  }
  if (stdout.trim() === "") return;
  let decision;
  try {
    decision = JSON.parse(stdout).hookSpecificOutput;
  } catch {
    throw new Error(`BLOCKED: the pstack-out-of-tree pre-tool-use gate printed what it should not: ${stdout.trim()}`);
  }
  if (decision?.permissionDecision !== "allow") throw new Error(decision?.permissionDecisionReason || "BLOCKED by the pstack-out-of-tree pre-tool-use gate.");
}

export default {
  id: "pstack-out-of-tree",
  async setup(ctx) {
    const directory = ctx.location?.directory ?? process.cwd();
    await ctx.tool.hook("execute.before", (event) => gate(event, directory));
  },
};
