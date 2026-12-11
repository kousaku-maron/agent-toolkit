import { describe, expect, it } from "vitest";
import type { Memento } from "../../src/collapsed";
import { GlobalStore } from "../../src/globalrecords";
import type { LogRef, RepoNode, Session, TitleRequest } from "../../src/model";
import { applyTitles, cleanTitle, titleRequests, withAgentTitles, RETRY_AFTER_MS, TITLE_MAX, TitleGenerator } from "../../src/titles";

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
    expect(cleanTitle("「題名: ログイン修正」")).toBe("ログイン修正");
    expect(cleanTitle("   ")).toBeUndefined();
    expect(cleanTitle("あ".repeat(80))).toBe(`${"あ".repeat(TITLE_MAX)}…`);
  });

  it("keeps brackets and quotes that belong to the title", () => {
    expect(cleanTitle("カード版会員登録の動作確認（WSL2移行後）")).toBe("カード版会員登録の動作確認（WSL2移行後）");
    expect(cleanTitle("「設定」と「表示」")).toBe("「設定」と「表示」");
    expect(cleanTitle('"a" vs "b"')).toBe('"a" vs "b"');
    expect(cleanTitle("「『題名』」")).toBe("題名");
  });
});

describe("TitleGenerator", () => {
  it("stores a title once and never asks again", async () => {
    const calls: string[] = [];
    const titles = new TitleGenerator(new GlobalStore(memento()), async (r) => (calls.push(r.key), `題名 ${r.key}`));
    titles.request([req("a")]);
    await titles.idle();
    titles.request([req("a")]);
    await titles.idle();
    expect(calls).toEqual(["a"]);
    expect(titles.title("a")).toBe("題名 a");
  });

  it("keeps titles across instances on the same storage (a window reload)", async () => {
    const m = memento();
    const first = new TitleGenerator(new GlobalStore(m), async () => "保存された題名");
    first.request([req("a")]);
    await first.idle();
    let called = false;
    const second = new TitleGenerator(new GlobalStore(m), async () => ((called = true), "別の題名"));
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
      new GlobalStore(m),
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
    const titles = new TitleGenerator(new GlobalStore(memento()), async (r) => (calls.push(`${r.key}:${model}`), `${r.key} by ${model}`));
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
    const titles = new TitleGenerator(new GlobalStore(memento()), async () => "\n\n");
    titles.request([req("a")]);
    await titles.idle();
    expect(titles.title("a")).toBeUndefined();
  });

  it("runs one generation at a time, in order, without duplicates", async () => {
    let running = 0;
    let maxRunning = 0;
    const order: string[] = [];
    const titles = new TitleGenerator(new GlobalStore(memento()), async (r) => {
      running++;
      maxRunning = Math.max(maxRunning, running);
      order.push(r.key);
      await new Promise((resolve) => setTimeout(resolve, 20));
      running--;
      return r.key;
    });
    titles.request([req("a"), req("b")]);
    // A refresh while "a" is being made must not queue it again.
    titles.request([req("a"), req("b"), req("c")]);
    await titles.idle();
    expect(maxRunning).toBe(1);
    expect(order).toEqual(["a", "b", "c"]);
  });

  it("tells listeners when a title arrives", async () => {
    const titles = new TitleGenerator(new GlobalStore(memento()), async () => "題名");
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
    name: "wt",
    titleSource: "worktree",
    worktreeName: "wt",
    path: "/w",
    branch: "b",
    status: "done",
    lastActivityAt: 0,
    lastPrompt: undefined,
    lastMessage: undefined,
    titleRequest: req("a"),
    ...over,
  });
  const nodes: RepoNode[] = [
    {
      repo: { id: "r", name: "r", path: "/r" },
      sessions: [
        session({}),
        session({ agentTitle: { title: "Claude の題名", by: "claude" } }),
        session({ name: "plain", worktreeName: "plain", titleRequest: undefined }),
      ],
    },
  ];

  it("shows the agent's title, else a generated one, else the name the row starts with", () => {
    const out = applyTitles(nodes, (key) => (key === "a" ? "生成した題名" : undefined));
    expect(out[0]!.sessions.map((s) => [s.name, s.titleSource])).toEqual([
      ["生成した題名", "generated"],
      ["Claude の題名", "agent"],
      ["plain", "worktree"],
    ]);
    expect(applyTitles(nodes, () => undefined)[0]!.sessions[0]!).toMatchObject({ name: "wt", titleSource: "worktree" });
  });

  it("asks to generate only for rows the agent has not titled", () => {
    expect(titleRequests(nodes)).toEqual([req("a")]);
  });

  it("reads agent titles on every call, so a retitled conversation shows its new title", async () => {
    const withLog = [{ ...nodes[0]!, sessions: [session({ logRef: { agent: "claude", orcaSessionId: "o1" } })] }];
    let title = "最初の題名";
    const find = async (cwd: string, ref: LogRef) => (cwd === "/w" && ref.orcaSessionId === "o1" ? { title, by: "claude" as const } : undefined);
    expect((await withAgentTitles(withLog, find))[0]!.sessions[0]!.agentTitle?.title).toBe("最初の題名");
    title = "変わった題名";
    const second = await withAgentTitles(withLog, find);
    expect(applyTitles(second, () => "生成した題名")[0]!.sessions[0]!.name).toBe("変わった題名");
    // A log that cannot be read leaves the row as it was.
    expect((await withAgentTitles(withLog, async () => Promise.reject(new Error("x"))))[0]!.sessions[0]!.agentTitle).toBeUndefined();
  });
});
