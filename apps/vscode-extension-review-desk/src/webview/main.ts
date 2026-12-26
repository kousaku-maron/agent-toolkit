// Runs inside the sidebar webview. Draws the rows and handles mouse/keyboard.
import { LOADING_TEXT } from "../html";
import { UI } from "../ui-text";
import type { FromWebview, PrState, Row, RowContext, ToWebview } from "../protocol";

declare function acquireVsCodeApi(): {
  postMessage(message: FromWebview): void;
  getState(): { selected?: string } | undefined;
  setState(state: { selected?: string }): void;
};

const vscode = acquireVsCodeApi();
const list = document.getElementById("list") as HTMLDivElement;
const message = document.getElementById("message") as HTMLParagraphElement;

let rows: readonly Row[] = [];
let selected: string | undefined = vscode.getState()?.selected;

/** The branch-shaped icon of each state; only the icon is colored. */
const PR_ICON: Record<PrState, string> = {
  open: "codicon-git-pull-request",
  draft: "codicon-git-pull-request-draft",
};

function icon(row: Row): HTMLElement {
  const el = document.createElement("span");
  el.className = "icon codicon";
  el.setAttribute("aria-hidden", "true");
  if (row.kind === "repo") el.classList.add(row.expanded ? "codicon-folder-opened" : "codicon-folder");
  else el.classList.add(PR_ICON[row.state], `pr-${row.state}`);
  return el;
}

function rowElement(row: Row, index: number): HTMLElement {
  const el = document.createElement("div");
  el.id = `row-${index}`;
  el.className = `row ${row.kind}`;
  el.setAttribute("role", "treeitem");
  el.setAttribute("aria-level", row.kind === "repo" ? "1" : "2");
  if (row.kind === "repo") el.setAttribute("aria-expanded", String(row.expanded));
  el.dataset.key = row.key;
  el.title = row.tooltip;
  if (row.kind === "pr") {
    const context: RowContext = { webviewSection: "pr", path: row.path, url: row.url, preventDefaultContextMenuItems: true };
    el.dataset.vscodeContext = JSON.stringify(context);
    el.setAttribute("aria-label", UI.prLabel(row.label, row.number, row.state));
  } else {
    el.dataset.vscodeContext = JSON.stringify({ preventDefaultContextMenuItems: true });
  }
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = row.label;
  el.append(icon(row), label);
  return el;
}

function select(key: string | undefined, scroll = true): void {
  selected = key;
  vscode.setState({ selected });
  let active: HTMLElement | undefined;
  for (const el of list.children as HTMLCollectionOf<HTMLElement>) {
    const on = el.dataset.key === key;
    el.setAttribute("aria-selected", String(on));
    if (on) active = el;
  }
  if (active) {
    list.setAttribute("aria-activedescendant", active.id);
    if (scroll) active.scrollIntoView({ block: "nearest" });
  } else {
    list.removeAttribute("aria-activedescendant");
  }
}

function open(row: Row | undefined): void {
  if (row?.kind === "pr") vscode.postMessage({ type: "open", path: row.path });
}

function toggle(row: Row | undefined): void {
  if (row?.kind === "repo") vscode.postMessage({ type: "toggle", repo: row.repo });
}

/** Repo rows toggle; PR rows open their worktree. */
function activate(row: Row | undefined): void {
  if (row?.kind === "repo") toggle(row);
  else open(row);
}

function codicon(name: string, ...extra: string[]): HTMLElement {
  const el = document.createElement("span");
  el.className = ["codicon", `codicon-${name}`, ...extra].join(" ");
  el.setAttribute("aria-hidden", "true");
  return el;
}

/** Loading line before the first load settles, else the error or "no PRs" text. */
function drawMessage(state: ToWebview): void {
  message.className = "";
  if (state.loading && state.rows.length === 0) {
    message.replaceChildren(codicon("loading", "spin"), ` ${LOADING_TEXT}`);
  } else if (state.message?.kind === "error") {
    const hint = document.createElement("span");
    hint.className = "hint";
    hint.textContent = UI.reloadHint;
    message.className = "error";
    message.replaceChildren(codicon("error"), ` ${state.message.text}`, document.createElement("br"), hint);
  } else if (state.message) {
    message.replaceChildren(state.message.text);
  } else {
    message.replaceChildren();
  }
  message.hidden = message.childNodes.length === 0;
}

function render(state: ToWebview): void {
  // A selected PR hidden by collapsing hands the selection to its repo.
  const before = rows.find((r) => r.key === selected);
  rows = state.rows;
  if (before?.kind === "pr" && !rows.some((r) => r.key === before.key)) selected = before.parentKey;
  drawMessage(state);
  list.replaceChildren(...rows.map(rowElement));
  if (!rows.some((r) => r.key === selected)) {
    selected = rows.find((r) => r.kind === "pr" && r.current)?.key;
  }
  select(selected, false);
}

function rowFromEvent(event: Event): Row | undefined {
  const el = (event.target as HTMLElement).closest<HTMLElement>(".row");
  return rows.find((r) => r.key === el?.dataset.key);
}

list.addEventListener("click", (event) => {
  const row = rowFromEvent(event);
  if (!row) return;
  select(row.key);
  activate(row);
});

// Right-click selects the row; VS Code then shows the webview/context menu.
list.addEventListener("contextmenu", (event) => {
  const row = rowFromEvent(event);
  if (row) select(row.key);
});

list.addEventListener("keydown", (event) => {
  const index = rows.findIndex((r) => r.key === selected);
  const move = (to: number) => {
    const row = rows[Math.max(0, Math.min(rows.length - 1, to))];
    if (row) select(row.key);
  };
  switch (event.key) {
    case "ArrowDown":
      move(index + 1);
      break;
    case "ArrowUp":
      move(index < 0 ? rows.length - 1 : index - 1);
      break;
    case "Home":
      move(0);
      break;
    case "End":
      move(rows.length - 1);
      break;
    case "ArrowLeft": {
      const row = rows[index];
      if (row?.kind === "repo") {
        if (row.expanded) toggle(row);
      } else if (row) {
        select(row.parentKey);
      }
      break;
    }
    case "ArrowRight": {
      const row = rows[index];
      if (row?.kind !== "repo") break;
      if (row.expanded === false) toggle(row);
      else move(index + 1);
      break;
    }
    case "Enter":
    case " ":
      activate(rows[index]);
      break;
    default:
      return;
  }
  event.preventDefault();
});

window.addEventListener("message", (event: MessageEvent<ToWebview>) => {
  if (event.data?.type === "state") render(event.data);
});

vscode.postMessage({ type: "ready" });
