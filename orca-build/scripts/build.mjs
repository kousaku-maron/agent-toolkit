// Bundles the extension (dist/extension.js) and the webviews (dist/webview.js for Repositories,
// dist/changes.js for the Explorer section), and copies their stylesheets and the codicon font into dist/.
import { cpSync, mkdirSync } from "node:fs";
import * as esbuild from "esbuild";

const production = process.argv.includes("--production");
const watch = process.argv.includes("--watch");

mkdirSync("dist/codicons", { recursive: true });
for (const file of ["codicon.css", "codicon.ttf"]) {
  cpSync(`node_modules/@vscode/codicons/dist/${file}`, `dist/codicons/${file}`);
}
cpSync("media/sidebar.css", "dist/sidebar.css");
cpSync("media/changes.css", "dist/changes.css");

const common = { bundle: true, minify: production, sourcemap: !production, logLevel: "info" };
const contexts = await Promise.all([
  esbuild.context({
    ...common,
    entryPoints: ["src/extension.ts"],
    format: "cjs",
    platform: "node",
    target: "node20",
    outfile: "dist/extension.js",
    external: ["vscode"],
  }),
  esbuild.context({
    ...common,
    entryPoints: ["src/webview/main.ts"],
    format: "iife",
    platform: "browser",
    target: "es2022",
    outfile: "dist/webview.js",
  }),
  esbuild.context({
    ...common,
    entryPoints: ["src/webview/changes.ts"],
    format: "iife",
    platform: "browser",
    target: "es2022",
    outfile: "dist/changes.js",
  }),
]);

if (watch) {
  await Promise.all(contexts.map((c) => c.watch()));
} else {
  await Promise.all(contexts.map((c) => c.rebuild()));
  await Promise.all(contexts.map((c) => c.dispose()));
}
