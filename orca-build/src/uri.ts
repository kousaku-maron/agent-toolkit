// Pure logic for the URI that opens a worktree folder. No `vscode` import.
import { UI } from "./ui-text";

export interface FolderUriParts {
  readonly scheme: "file";
  readonly authority: "";
  readonly path: string;
}

/**
 * The URI this extension passes to `vscode.openFolder`: always `file://<path>`.
 *
 * This is a workspace extension, so in a tunnel window it runs in the remote
 * extension host, which VS Code starts with `--transformURIs`. That host
 * rewrites every outgoing `file://<path>` to `vscode-remote://<current
 * authority><path>` (and incoming `vscode-remote://` to `file://`, so the
 * authority is never visible to the extension). A file URI therefore opens
 * the worktree on the same remote the window is connected to, and on the
 * local machine when there is no remote.
 */
export function folderUriParts(path: string): FolderUriParts {
  if (!path.startsWith("/")) {
    throw new Error(UI.notAbsolute(path));
  }
  return { scheme: "file", authority: "", path };
}

