import assert from "node:assert/strict";
import { test } from "node:test";
import { parseWebhookInput } from "../scripts/webhook-input.ts";

const HOOK = `https://hooks.example/hooks/wh_${"a1".repeat(8)}`;
const KEY = `orcawh_${"k-_".repeat(14)}k`;

test("a URL that ends in its key gives the key as the bearer", () => {
  assert.deepEqual(parseWebhookInput(`${HOOK}/${KEY}\n`, ""), { url: HOOK, bearer: KEY });
  assert.deepEqual(parseWebhookInput(`${HOOK}/${KEY}`, KEY), { url: HOOK, bearer: KEY });
});

test("a URL without a key keeps its path and needs a bearer", () => {
  assert.deepEqual(parseWebhookInput(HOOK, ` ${KEY} `), { url: HOOK, bearer: KEY });
  assert.throws(() => parseWebhookInput(HOOK, ""), /holds no key/);
});

test("ambiguous or damaged input is refused without repeating it", () => {
  const cases: [string, string][] = [
    [`${HOOK}/${KEY}`, "another-bearer"],
    [`${HOOK}/${KEY.slice(0, -1)}`, "another-bearer"],
    [`${HOOK}?key=${KEY}`, "another-bearer"],
    [KEY, ""],
  ];
  for (const [url, bearer] of cases) {
    assert.throws(
      () => parseWebhookInput(url, bearer),
      (error: Error) => !error.message.includes("orcawh_") && !error.message.includes("another-bearer"),
    );
  }
});
