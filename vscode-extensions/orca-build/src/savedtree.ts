// The last successfully loaded tree, kept in a file so the view can show it before the first load ends.
// A file, not globalState: every globalState save is broadcast to all windows (see globalrecords.ts), and the tree is large.
// No `vscode` import.
import { readFileSync } from "node:fs";
import { mkdir, rename, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import type { RepoNode } from "./model";

const VERSION = 1;

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const isString = (v: unknown): v is string => typeof v === "string";

function isNode(v: unknown): v is RepoNode {
  if (!isRecord(v) || !isRecord(v.repo) || !Array.isArray(v.sessions)) return false;
  return isString(v.repo.id) && isString(v.repo.name) && isString(v.repo.path);
}

/** The boundary parse: anything that is not a current-version file of nodes gives `[]`. */
export function readSavedTree(file: string): readonly RepoNode[] {
  try {
    const parsed: unknown = JSON.parse(readFileSync(file, "utf8"));
    if (!isRecord(parsed) || parsed.version !== VERSION || !Array.isArray(parsed.nodes)) return [];
    return parsed.nodes.every(isNode) ? parsed.nodes : [];
  } catch {
    return [];
  }
}

/** Writes the tree atomically, skips a tree equal to the last written one, and keeps one write in flight (latest wins). Errors are swallowed: this is a cache. */
export class SavedTree {
  private written = "";
  private pending: string | undefined;
  private writing = false;

  constructor(private readonly file: string) {}

  save(nodes: readonly RepoNode[]): void {
    const json = JSON.stringify({ version: VERSION, nodes });
    if (json === this.written) return;
    this.pending = json;
    if (!this.writing) void this.drain();
  }

  private async drain(): Promise<void> {
    this.writing = true;
    try {
      while (this.pending !== undefined) {
        const json = this.pending;
        this.pending = undefined;
        if (json === this.written) continue;
        try {
          await mkdir(dirname(this.file), { recursive: true });
          const temp = `${this.file}.${process.pid}.tmp`;
          await writeFile(temp, json);
          await rename(temp, this.file);
          this.written = json;
        } catch {
          // Not saved this time; the next successful load tries again.
        }
      }
    } finally {
      this.writing = false;
    }
  }
}
