import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { TOOLS } from "../src/tools.ts";

const HEADING = "\n## The rule that comes first\n";

function prompt(name: string): [own: string, shared: string] {
  const parts = readFileSync(new URL(`../prompts/${name}.md`, import.meta.url), "utf8").split(HEADING);
  assert.equal(parts.length, 2, `prompts/${name}.md needs the heading "${HEADING.trim()}" once`);
  return parts as [string, string];
}

test("from the first rule on, every prompt says the same", () => {
  const [, orca] = prompt("orca");
  const [, muse] = prompt("muse");
  assert.equal(muse, orca, `Change the text after "${HEADING.trim()}" in both prompts/orca.md and prompts/muse.md.`);
});

test("every prompt names every tool, also for a bot that calls it over HTTPS", () => {
  for (const name of ["orca", "muse"]) {
    const [own] = prompt(name);
    for (const { listing } of TOOLS) {
      assert.ok(own.includes(`\`${listing.name}\``), `prompts/${name}.md does not name ${listing.name}`);
      assert.ok(own.includes(`/v1/${listing.name}`), `prompts/${name}.md does not show /v1/${listing.name}`);
    }
  }
});
