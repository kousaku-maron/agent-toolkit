import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const manifest = JSON.parse(readFileSync(join(__dirname, "..", "..", "package.json"), "utf8"));

describe("package.json", () => {
  // Without this, a worktree opened in Restricted Mode (not yet trusted)
  // disables the extension and the Orca Build view disappears.
  it("keeps working in untrusted workspaces", () => {
    expect(manifest.capabilities.untrustedWorkspaces.supported).toBe(true);
  });

  // That is safe only because a workspace cannot choose what gets executed or scanned.
  it("keeps settings that pick commands and folders machine-scoped", () => {
    const props = manifest.contributes.configuration.properties;
    expect(props["orcaBuild.orcaPath"].scope).toBe("machine");
    expect(props["orcaBuild.wrappedRepos"].scope).toBe("machine");
    expect(props["orcaBuild.claudePath"].scope).toBe("machine");
    expect(props["orcaBuild.titleModel"].scope).toBe("machine");
    expect(props["orcaBuild.titleEffort"].scope).toBe("machine");
    expect(props["orcaBuild.ghPath"].scope).toBe("machine");
  });

  // The Viewed commands make sense only for the PR's files; every menu must say so.
  it("offers the Viewed commands only where the controller's context keys or SCM states allow", () => {
    const controller = readFileSync(join(__dirname, "..", "..", "src", "viewed", "controller.ts"), "utf8");
    const folder = readFileSync(join(__dirname, "..", "..", "src", "diffbase", "folder.ts"), "utf8");
    const entries = Object.entries(manifest.contributes.menus as Record<string, { command: string; when?: string }[]>).flatMap(
      ([menu, items]) => items.filter((i) => i.command.startsWith("orcaBuild.viewed.")).map((i) => ({ menu, ...i })),
    );
    expect(new Set(entries.map((e) => e.menu))).toEqual(
      new Set(["explorer/context", "editor/title", "scm/resourceState/context", "commandPalette"]),
    );
    for (const { menu, command, when } of entries) {
      const state = command === "orcaBuild.viewed.mark" ? "unviewed" : "viewed";
      if (menu === "scm/resourceState/context") {
        expect(when).toBe(`scmProvider == orcaBuild.diffBase && scmResourceState == ${state}`);
        expect(folder).toContain("contextValue: viewed,");
        expect(folder).toContain(`type FileViewed = "viewed" | "unviewed" | undefined;`);
      } else {
        expect(when).toContain(`resourcePath in orcaBuild.viewed.${state}`);
        expect(controller).toContain(`"orcaBuild.viewed.${state}"`);
      }
    }
  });
});
