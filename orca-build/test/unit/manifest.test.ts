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
  });
});
