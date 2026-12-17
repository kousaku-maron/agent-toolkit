import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CollapsedRepos, type Memento } from "../../src/collapsed";
import { entriesOf, GlobalStore } from "../../src/globalrecords";

type Value = Readonly<Record<string, unknown>>;

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);

/**
 * globalState as VS Code 1.150 keeps it: one value for all keys of the extension, copied into each window.
 * A window sends its whole copy a moment after a change, writes it 100 ms after its last change, and 100 ms after
 * the last write every window, the writer included, has its copy replaced with the stored value.
 */
class GlobalState {
  disk: Value = {};
  private readonly windows: { copy: Value }[] = [];
  private notice: NodeJS.Timeout | undefined;

  window(note = "メモ") {
    const window = { copy: this.disk };
    this.windows.push(window);
    let sending: Promise<void> | undefined;
    let write: NodeJS.Timeout | undefined;
    const send = () =>
      new Promise<void>((resolve) => {
        setTimeout(() => {
          sending = undefined;
          const sent = window.copy;
          clearTimeout(write);
          write = setTimeout(() => this.store(sent), 100);
          resolve();
        }, 0);
      });
    const memento: Memento = {
      get: <T>(key: string, fallback: T) => (key in window.copy ? (window.copy[key] as T) : fallback),
      update: (key, value) => {
        window.copy = { ...window.copy, [key]: JSON.parse(JSON.stringify(value)) };
        return (sending ??= send());
      },
    };
    const store = new GlobalStore(memento);
    // A second key next to the collapsed repos, written once per entry like any other record.
    const notes = store.open(
      "notes",
      (stored) => entriesOf(stored).filter((e): e is [string, string] => typeof e[1] === "string"),
      () => 0,
    );
    const read = (key: string) => notes.read().get(key);
    const make = (key: string) => {
      if (read(key) === undefined) void notes.set(key, `${note} ${key}`);
    };
    return { repos: new CollapsedRepos(store), note: read, make };
  }

  private store(value: Value): void {
    this.disk = value;
    clearTimeout(this.notice);
    this.notice = setTimeout(() => {
      for (const w of this.windows) w.copy = this.disk;
    }, 100);
  }
}


/** Times between two changes: before, during and after the notice about the first. */
const GAPS = Array.from({ length: 41 }, (_, i) => i * 10);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("one window", () => {
  it("never loses an entry of another key written soon after a click", async () => {
    for (const gap of GAPS) {
      const state = new GlobalState();
      const w = state.window();
      void w.repos.toggle("/a");
      await wait(gap);
      w.make("s1");
      await wait(1);
      for (let t = 0; t < 500; t += 5) {
        expect(w.note("s1"), `gap ${gap}, after ${t}`).toBe("メモ s1");
        await wait(5);
      }
    }
  });

  it("stores every change, whatever the time between them", async () => {
    for (const gap of GAPS) {
      for (const next of [0, 50, 92, 110, 150, 190]) {
        const state = new GlobalState();
        const w = state.window();
        void w.repos.toggle("/a");
        await wait(gap);
        w.make("s1");
        await wait(next);
        void w.repos.toggle("/b");
        await wait(3000);
        const reloaded = state.window();
        expect(reloaded.note("s1"), `gaps ${gap}, ${next}`).toBe("メモ s1");
        expect([...reloaded.repos.keys].sort(), `gaps ${gap}, ${next}`).toEqual(["/a", "/b"]);
      }
    }
  });

  it("shows the last of two quick clicks on a repo all the time", async () => {
    for (const gap of GAPS) {
      const w = new GlobalState().window();
      void w.repos.toggle("/a");
      await wait(gap);
      void w.repos.toggle("/a");
      for (let t = 0; t < 500; t += 5) {
        expect([...w.repos.keys], `gap ${gap}, after ${t}`).toEqual([]);
        await wait(5);
      }
    }
  });
});

describe("two windows", () => {
  it("end up with the entries and clicks of both", async () => {
    for (const gap of GAPS) {
      const state = new GlobalState();
      const [a, b] = [state.window(), state.window()];
      void a.repos.toggle("/both");
      await wait(3000);
      a.make("s1");
      void a.repos.toggle("/a");
      await wait(gap);
      b.make("s2");
      void b.repos.toggle("/both");
      await wait(5000);
      for (const w of [a, b, state.window()]) {
        expect([w.note("s1"), w.note("s2")], `gap ${gap}`).toEqual(["メモ s1", "メモ s2"]);
        expect([...w.repos.keys], `gap ${gap}`).toEqual(["/a"]);
      }
    }
  });

  it("agree on one entry when both wrote one, and then stop saving", async () => {
    for (const gap of GAPS) {
      const state = new GlobalState();
      const [a, b] = [state.window("A のメモ"), state.window("B のメモ")];
      a.make("s1");
      await wait(gap);
      b.make("s1");
      await wait(5000);
      const saved = state.disk;
      await wait(5000);
      expect(state.disk).toBe(saved);
      expect(["A のメモ s1", "B のメモ s1"]).toContain(a.note("s1"));
      for (const w of [b, state.window()]) expect(w.note("s1"), `gap ${gap}`).toBe(a.note("s1"));
    }
  });
});
