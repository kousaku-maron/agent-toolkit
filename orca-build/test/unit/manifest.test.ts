import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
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
  });

  // The Viewed commands make sense only for files changed since the diff base; every menu must say so.
  it("offers the Viewed commands only where the controller's context keys or SCM states allow", () => {
    const controller = readFileSync(join(__dirname, "..", "..", "src", "viewed", "controller.ts"), "utf8");
    const folder = readFileSync(join(__dirname, "..", "..", "src", "diffbase", "folder.ts"), "utf8");
    const entries = Object.entries(manifest.contributes.menus as Record<string, { command?: string; when?: string }[]>).flatMap(
      ([menu, items]) => items.filter((i) => i.command?.startsWith("orcaBuild.viewed.")).map((i) => ({ menu, ...i })),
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
        // Mark and Unmark hang on the same VIEWED key, so one setContext swaps them and one always shows.
        expect(when).toContain(
          state === "viewed"
            ? "resourcePath in orcaBuild.viewed.viewed"
            : "resourcePath in orcaBuild.viewed.changed && resourcePath not in orcaBuild.viewed.viewed",
        );
        expect(controller).toContain(`"orcaBuild.viewed.changed"`);
        expect(controller).toContain(`"orcaBuild.viewed.viewed"`);
      }
    }
  });

  // Every icon the manifest names ships in the .vsix, and the gallery icon is a PNG (vsce rejects SVG).
  it("names icon files that exist", () => {
    const root = join(__dirname, "..", "..");
    expect(manifest.icon).toMatch(/\.png$/);
    const paths: string[] = [manifest.icon];
    for (const c of manifest.contributes.viewsContainers.activitybar) paths.push(c.icon);
    for (const c of [...manifest.contributes.commands, ...manifest.contributes.submenus]) {
      if (typeof c.icon === "object") paths.push(c.icon.light, c.icon.dark);
    }
    for (const p of paths) {
      expect(p.startsWith("resources/"), p).toBe(true);
      expect(existsSync(join(root, p)), p).toBe(true);
    }
  });

  // VS Code caches extension files for a year by path, so an icon whose content changes must change its path.
  it("names every SVG icon after a hash of its content", () => {
    const root = join(__dirname, "..", "..");
    const paths = new Set(JSON.stringify(manifest).match(/resources\/[\w.-]+\.svg/g));
    expect(paths.size).toBeGreaterThan(0);
    for (const p of paths) {
      const hash = createHash("sha256").update(readFileSync(join(root, p))).digest("hex").slice(0, 8);
      expect(p, `${p}: run \`node scripts/hash-icons.mjs\` after editing an icon`).toMatch(new RegExp(`-${hash}\\.svg$`));
    }
  });

  // The owner chose these words for the editor title's comment menu.
  it("names the comment menu's items as agreed", () => {
    const title = (id: string) => manifest.contributes.commands.find((c: { command: string }) => c.command === id)?.title;
    const items = (manifest.contributes.menus[manifest.contributes.submenus[0].id] as { command: string }[]).map((i) => title(i.command));
    expect(manifest.contributes.submenus[0].label).toBe("Comments for AI (Orca Build)");
    expect(items).toEqual(["Copy All Comments for AI", "Copy All Comments for AI (Excluding Outdated)", "Delete Outdated Comments", "Delete All Comments"]);
  });
});
