import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { SCHEMA } from "../src/schema.ts";

/** Every SQL text in a source file, with an interpolated column list replaced by a column. */
function queriesIn(file: string): string[] {
  const source = readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
  return [...source.matchAll(/(["`])((?:SELECT|INSERT|UPDATE|DELETE)\s[^"`]*)\1/g)].map(([, , sql = ""]) => sql.replaceAll(/\$\{\w+\}/g, "id"));
}

test("no query reads the whole messages table", () => {
  const database = new DatabaseSync(":memory:");
  database.exec(SCHEMA);
  const queries = ["ledger.ts", "registry.ts"].flatMap(queriesIn).filter((sql) => sql.includes("messages"));
  assert.ok(queries.length > 15, `found only ${queries.length} queries`);
  for (const sql of queries) {
    const plan = database.prepare(`EXPLAIN QUERY PLAN ${sql}`).all().map(({ detail }) => String(detail));
    assert.deepEqual(plan.filter((step) => step.startsWith("SCAN messages")), [], sql);
  }
});
