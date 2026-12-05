// Runs inside the Explorer section's webview: the Viewed progress.
import type { FromChanges, ToChanges } from "../changes/protocol";

declare function acquireVsCodeApi(): { postMessage(message: FromChanges): void };

const vscode = acquireVsCodeApi();
const root = document.getElementById("root") as HTMLElement;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text) e.textContent = text;
  return e;
}

const viewed = el("section", "block");
const viewedHeading = el("h2", undefined, "Viewed");
const viewedFolder = el("span", "folder");
viewedHeading.append(viewedFolder);
const bar = el("div", "bar");
const barFill = el("div", "fill");
bar.append(barFill);
bar.setAttribute("aria-hidden", "true");
const viewedLine = el("p", "line");
viewedLine.setAttribute("aria-live", "polite");
viewed.append(viewedHeading, bar, viewedLine);

const message = el("p", "line muted");

function render(next: ToChanges): void {
  if (next.type === "message") {
    message.textContent = next.message;
    root.replaceChildren(message);
    return;
  }
  if (root.firstChild !== viewed) root.replaceChildren(viewed);
  const v = next.viewed;
  viewedFolder.textContent = next.folder ? ` · ${next.folder}` : "";
  viewed.hidden = v.kind === "hidden";
  bar.hidden = v.kind !== "progress";
  if (v.kind === "progress") barFill.style.width = `${(100 * v.viewed) / v.total}%`;
  viewedLine.textContent = v.kind === "hidden" ? "" : v.text;
  viewedLine.className = `line ${v.kind === "note" ? "muted" : "plain"}`;
}

window.addEventListener("message", (event: MessageEvent<ToChanges>) => {
  if (event.data?.type === "state" || event.data?.type === "message") render(event.data);
});

vscode.postMessage({ type: "ready" });
