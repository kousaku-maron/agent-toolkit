// Renames every SVG icon package.json names to `<name>-<hash>.svg`, the hash taken from its content, and
// rewrites package.json to match. VS Code serves extension files with a one-year cache under a URL that
// only changes with the file's path, so an icon whose content changes keeps showing the old copy (or a
// blank) on clients that fetched it before. Run it after editing an icon: `node scripts/hash-icons.mjs`.
import { createHash } from "node:crypto";
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const manifestPath = join(root, "package.json");
let text = readFileSync(manifestPath, "utf8");

export const iconHash = (content) => createHash("sha256").update(content).digest("hex").slice(0, 8);

for (const path of new Set(text.match(/resources\/[\w.-]+\.svg/g))) {
  const hash = iconHash(readFileSync(join(root, path)));
  const base = path.replace(/(-[0-9a-f]{8})?\.svg$/, "");
  const next = `${base}-${hash}.svg`;
  if (next === path) continue;
  renameSync(join(root, path), join(root, next));
  text = text.replaceAll(`"${path}"`, `"${next}"`);
  console.log(`${path} -> ${next}`);
}
writeFileSync(manifestPath, text);
