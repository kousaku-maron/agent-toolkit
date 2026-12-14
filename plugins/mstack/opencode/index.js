// OpenCode 2 server plugin: registers each skill under plugins/mstack/skills/
// as mstack-<name>. A skill with disable-model-invocation: true gets
// autoinvoke: false, so it runs only when the user names it, as in Claude Code.
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const skillsDir = join(dirname(dirname(fileURLToPath(import.meta.url))), "skills");

function readSkill(name) {
  const path = join(skillsDir, name, "SKILL.md");
  const text = readFileSync(path, "utf8");
  const match = text.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  if (!match) throw new Error(`Missing frontmatter: ${path}`);
  const meta = Bun.YAML.parse(match[1]);
  return {
    id: `mstack-${name}`,
    name: meta.name,
    description: meta.description,
    autoinvoke: meta["disable-model-invocation"] !== true,
    path,
    content: text.slice(match[0].length),
  };
}

export default {
  id: "mstack",
  async setup(ctx) {
    const skills = readdirSync(skillsDir, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => readSkill(entry.name));
    await ctx.skill.transform((editor) => {
      for (const skill of skills) {
        if (!editor.get(skill.id)) editor.add(skill);
      }
    });
  },
};
