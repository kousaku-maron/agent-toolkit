import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { unstable_readConfig as readConfig } from "wrangler";
import { ADD_SERVICE, INDEXES, TABLES } from "../src/schema.ts";

/** Every SQL text in a source file, with the constants of that file filled in. */
function queriesIn(file: string): string[] {
  const source = readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
  const constants = new Map([...source.matchAll(/^const (\w+) =\s+(["`])([^"`]*)\2;/gm)].map(([, name, , value]) => [name, value]));
  return [...source.matchAll(/(["`])((?:WITH|SELECT|INSERT|UPDATE|DELETE)\s[^"`]*)\1/g)].map(([, , sql = ""]) =>
    sql.replaceAll(/\$\{(\w+)\}/g, (_, name: string) => {
      const value = constants.get(name);
      assert.ok(value, `${file} has no constant ${name}`);
      return value;
    }),
  );
}

test("no query reads the whole messages table, or sorts what it finds there", () => {
  const database = new DatabaseSync(":memory:");
  database.exec(TABLES + INDEXES);
  database.exec(ADD_SERVICE);
  const queries = ["ledger.ts", "log.ts", "ping.ts", "registry.ts"].flatMap(queriesIn).filter((sql) => sql.includes("messages"));
  assert.ok(queries.length > 15, `found only ${queries.length} queries`);
  // The index open_requests holds only the open requests.
  for (const sql of queries) {
    const plan = database.prepare(`EXPLAIN QUERY PLAN ${sql}`).all().map(({ detail }) => String(detail));
    assert.deepEqual(plan.filter((step) => /^SCAN messages(?! USING INDEX open_requests)|TEMP B-TREE/.test(step)), [], sql);
  }
});

test("the shipped configuration logs no URL and has the cron trigger", () => {
  const config = readConfig({ config: fileURLToPath(new URL("../wrangler.jsonc", import.meta.url)) });
  // A log line holds the request URL, and the signal URL is a secret.
  assert.equal(config.observability?.enabled, false);
  assert.equal(config.preview_urls, false);
  assert.deepEqual(config.triggers.crons, ["* * * * *"]);
});

test("nothing in the relay can schedule its own next run", () => {
  const files = readdirSync(new URL("../src/", import.meta.url));
  assert.ok(files.includes("relay.ts"));
  for (const file of files) {
    const source = readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
    assert.doesNotMatch(source, /setAlarm|getAlarm|\balarm\s*\(|setTimeout|setInterval/, file);
  }
});
