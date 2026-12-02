import { describe, expect, it } from "vitest";
import type { Memento } from "../../src/collapsed";
import type { RepoNode, Session, TitleRequest } from "../../src/model";
import { applyTitles, cleanTitle, RETRY_AFTER_MS, TITLE_MAX, TitleGenerator } from "../../src/titles";

function memento(): Memento & { data: Record<string, unknown> } {
  const data: Record<string, unknown> = {};
  return {
    data,
    get: <T>(key: string, fallback: T) => (key in data ? (data[key] as T) : fallback),
    update: async (key: string, value: unknown) => void (data[key] = value),
  };
}

const req = (key: string): TitleRequest => ({ key, firstPrompt: `依頼 ${key}`, lastReply: undefined });

describe("cleanTitle", () => {
  it("takes the first line and strips quotes and labels", () => {
    expect(cleanTitle("\n「ログイン不具合の修正」\n説明")).toBe("ログイン不具合の修正");
    expect(cleanTitle("題名: PR #12 のレビュー対応")).toBe("PR #12 のレビュー対応");
    expect(cleanTitle("   ")).toBeUndefined();
    expect(cleanTitle("あ".repeat(80))).toBe(`${"あ".repeat(TITLE_MAX)}…`);
  });
});

describe("TitleGenerator", () => {
  it("stores a title once and never asks again", async () => {
    const calls: string[] = [];
    const titles = new TitleGenerator(memento(), async (r) => (calls.push(r.key), `題名 ${r.key}`));
    titles.request([req("a")]);
    await titles.idle();
    titles.request([req("a")]);
    await titles.idle();
    expect(calls).toEqual(["a"]);
    expect(titles.title("a")).toBe("題名 a");
  });

  it("keeps titles across instances on the same storage (a window reload)", async () => {
    const m = memento();
    const first = new TitleGenerator(m, async () => "保存された題名");
    first.request([req("a")]);
    await first.idle();
    let called = false;
    const second = new TitleGenerator(m, async () => ((called = true), "別の題名"));
    second.request([req("a")]);
    await second.idle();
    expect(second.title("a")).toBe("保存された題名");
    expect(called).toBe(false);
  });

  it("records failures and does not retry within an hour", async () => {
    let now = 1_000_000;
    let calls = 0;
    const m = memento();
    const titles = new TitleGenerator(
      m,
      async () => {
        calls++;
        throw new Error("not logged in");
      },
      () => now,
    );
    titles.request([req("a")]);
    await titles.idle();
    expect(titles.title("a")).toBeUndefined();
    expect((m.data["orcaBuild.generatedTitles"] as Record<string, unknown>).a).toEqual({
      failedAt: 1_000_000,
      error: "not logged in",
    });
    now += RETRY_AFTER_MS - 1;
    titles.request([req("a")]);
    await titles.idle();
    expect(calls).toBe(1);
    now += 1;
    titles.request([req("a")]);
    await titles.idle();
    expect(calls).toBe(2);
  });

  it("keeps stored titles when the model changes; the new model only makes missing ones", async () => {
    // Stands in for the extension, which reads orcaBuild.titleModel / titleEffort on every call.
    let model = "haiku";
    const calls: string[] = [];
    const titles = new TitleGenerator(memento(), async (r) => (calls.push(`${r.key}:${model}`), `${r.key} by ${model}`));
    titles.request([req("a")]);
    await titles.idle();
    model = "sonnet";
    titles.request([req("a"), req("b")]);
    await titles.idle();
    expect(calls).toEqual(["a:haiku", "b:sonnet"]);
    expect(titles.title("a")).toBe("a by haiku");
    expect(titles.title("b")).toBe("b by sonnet");
  });

  it("treats empty output as a failure", async () => {
    const titles = new TitleGenerator(memento(), async () => "\n\n");
    titles.request([req("a")]);
    await titles.idle();
    expect(titles.title("a")).toBeUndefined();
  });

  it("runs one generation at a time, in order, without duplicates", async () => {
    let running = 0;
    let maxRunning = 0;
    const order: string[] = [];
    const titles = new TitleGenerator(memento(), async (r) => {
      running++;
      maxRunning = Math.max(maxRunning, running);
      order.push(r.key);
      await new Promise((resolve) => setTimeout(resolve, 20));
      running--;
      return r.key;
    });
    titles.request([req("a"), req("b")]);
    titles.request([req("b"), req("c")]);
    await titles.idle();
    expect(maxRunning).toBe(1);
    expect(order).toEqual(["a", "b", "c"]);
  });

  it("tells listeners when a title arrives", async () => {
    const titles = new TitleGenerator(memento(), async () => "題名");
    let changes = 0;
    titles.onChange(() => changes++);
    titles.request([req("a")]);
    await titles.idle();
    expect(changes).toBe(1);
  });
});

describe("applyTitles", () => {
  const session = (over: Partial<Session>): Session => ({
    worktreeId: "w",
    repoId: "r",
    name: "会話名",
    titleSource: "conversation",
    worktreeName: "wt",
    path: "/w",
    branch: "b",
    status: "done",
    lastActivityAt: 0,
    lastPrompt: undefined,
    lastMessage: undefined,
    workingAgentText: [],
    titleRequest: req("a"),
    ...over,
  });
  const nodes: RepoNode[] = [
    {
      repo: { id: "r", name: "r", path: "/r" },
      sessions: [session({}), session({ name: "作業名", titleSource: "task", titleRequest: undefined })],
    },
  ];

  it("replaces only conversation-name titles that have a generated title", () => {
    const out = applyTitles(nodes, (key) => (key === "a" ? "生成した題名" : undefined));
    expect(out[0]!.sessions.map((s) => [s.name, s.titleSource])).toEqual([
      ["生成した題名", "generated"],
      ["作業名", "task"],
    ]);
    expect(applyTitles(nodes, () => undefined)[0]!.sessions[0]!.name).toBe("会話名");
  });
});
