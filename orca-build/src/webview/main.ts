// Runs inside the sidebar webview. Draws the rows and handles mouse/keyboard.
import type { PrState, PullRequest, SessionStatus } from "../model";
import { LOADING_TEXT } from "../html";
import type { FromWebview, Row, RowContext, ToWebview } from "../protocol";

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

function icon(row: Row): HTMLElement {
  const el = document.createElement("span");
  el.className = "icon";
  el.setAttribute("aria-hidden", "true");
  if (row.kind === "repo") {
    el.classList.add("codicon", row.expanded ? "codicon-folder-opened" : "codicon-folder");
  } else {
    drawStatus(el, row.status);
  }
  return el;
}

/** Spinner or a dot, drawn into `el`; `none` leaves it empty so the label stays aligned. */
function drawStatus(el: HTMLElement, status: SessionStatus): void {
  if (status === "running") {
    el.classList.add("codicon", "codicon-loading", "spin");
  } else if (status !== "none") {
    const dot = document.createElement("span");
    dot.className = `dot ${status}`;
    el.append(dot);
  }
}

const STATUS_TEXT = { running: "running", unread: "unread", done: "done" } as const;

const PR_STATE: Record<PrState, { text: string; icon: string }> = {
  open: { text: "Open", icon: "codicon-git-pull-request" },
  draft: { text: "Draft", icon: "codicon-git-pull-request-draft" },
  merged: { text: "Merged", icon: "codicon-git-merge" },
  closed: { text: "Closed", icon: "codicon-git-pull-request-closed" },
};

function prElement(pr: PullRequest): HTMLElement {
  const el = document.createElement("span");
  el.className = "pr";
  const icon = document.createElement("span");
  icon.className = `codicon ${PR_STATE[pr.state].icon} pr-${pr.state}`;
  icon.setAttribute("aria-hidden", "true");
  const title = document.createElement("span");
  title.className = "pr-title";
  title.textContent = pr.title;
  el.append(icon, title);
  el.title = `#${pr.number} ${pr.title} (${PR_STATE[pr.state].text})`;
  el.addEventListener("click", (event) => {
    event.stopPropagation();
    vscode.postMessage({ type: "openPr", url: pr.url });
  });
  return el;
}

function rowElement(row: Row, index: number): HTMLElement {
  const el = document.createElement("div");
  el.id = `row-${index}`;
  el.className = `row ${row.kind}`;
  el.setAttribute("role", "treeitem");
  el.setAttribute("aria-level", row.kind === "repo" ? "1" : "2");
  if (row.kind === "repo" && row.expanded !== undefined) el.setAttribute("aria-expanded", String(row.expanded));
  el.dataset.key = row.key;
  el.title = row.tooltip;
  const context: RowContext = { webviewSection: row.kind, path: row.path, preventDefaultContextMenuItems: true };
  el.dataset.vscodeContext = JSON.stringify(context);
  const pr = row.kind === "session" ? row.pr : undefined;
  el.setAttribute(
    "aria-label",
    (row.kind === "session"
      ? row.status === "none"
        ? row.label
        : `${row.label}, ${STATUS_TEXT[row.status]}`
      : row.summary
        ? `${row.label}, has ${STATUS_TEXT[row.summary]} sessions`
        : row.label) + (pr ? `, PR #${pr.number} ${PR_STATE[pr.state].text}` : ""),
  );

  const label = document.createElement("span");
  label.className = "label";
  label.textContent = row.label;
  if (pr) {
    const text = document.createElement("span");
    text.className = "text";
    text.append(label, prElement(pr));
    el.classList.add("has-pr");
    el.append(icon(row), text);
  } else {
    el.append(icon(row), label);
  }
  if (row.kind === "session" && row.age) {
    const age = document.createElement("span");
    age.className = "age";
    age.textContent = row.age;
    el.append(age);
  }
  if (row.kind === "repo" && row.summary) {
    // Collapsed repo: a small marker so hidden activity is still noticed.
    const summary = document.createElement("span");
    summary.className = "icon summary";
    summary.setAttribute("aria-hidden", "true");
    drawStatus(summary, row.summary);
    el.append(summary);
  }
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
  if (row?.kind === "session") vscode.postMessage({ type: "open", path: row.path });
}

function toggle(row: Row | undefined): void {
  if (row?.kind === "repo" && row.expanded !== undefined) vscode.postMessage({ type: "toggle", path: row.path });
}

/** Repo rows toggle; session rows open their worktree. */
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

/** Loading line before the first load settles, else the error or "no repositories" text. */
function drawMessage(state: ToWebview): void {
  message.className = "";
  if (state.loading && state.rows.length === 0) {
    message.replaceChildren(codicon("loading", "spin"), ` ${LOADING_TEXT}`);
  } else if (state.message?.kind === "error") {
    const hint = document.createElement("span");
    hint.className = "hint";
    hint.textContent = "Use ⟳ at the top right to reload.";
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
  // A selected session hidden by collapsing hands the selection to its repo.
  const before = rows.find((r) => r.key === selected);
  rows = state.rows;
  if (before?.kind === "session" && !rows.some((r) => r.key === before.key)) selected = before.parentKey;
  drawMessage(state);
  list.replaceChildren(...rows.map(rowElement));
  if (!rows.some((r) => r.key === selected)) {
    selected = rows.find((r) => r.kind === "session" && r.current)?.key;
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
      else if (row.expanded) move(index + 1);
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
