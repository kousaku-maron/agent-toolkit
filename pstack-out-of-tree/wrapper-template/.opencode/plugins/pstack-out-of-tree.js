// Registers the pstack-out-of-tree PreToolUse gate in OpenCode 2. The plugin
// itself lives in the installed pstack-out-of-tree, so `git pull` there updates
// it. Without it, shell commands and MCP tools are blocked.
import { homedir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const engine = process.env.PSTACK_OUT_OF_TREE_DIR || join(process.env.XDG_CONFIG_HOME || join(homedir(), ".config"), "pstack-out-of-tree");
let plugin;
try {
  plugin = (await import(pathToFileURL(join(engine, "scripts/opencode/pre-tool-use.mjs")).href)).default;
} catch (error) {
  plugin = {
    id: "pstack-out-of-tree",
    async setup(ctx) {
      await ctx.tool.hook("execute.before", (event) => {
        if (event.tool !== "shell" && !event.info?.options?.namespace) return;
        throw new Error(`BLOCKED: the pstack-out-of-tree pre-tool-use gate did not run (${error.message}); reinstall pstack-out-of-tree.`);
      });
    },
  };
}
export default plugin;
