// Runs inside the sidebar webview. Draws the rows and handles mouse/keyboard.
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
    el.classList.add("codicon", "codicon-folder");
  } else if (row.status === "running") {
    el.classList.add("codicon", "codicon-loading", "spin");
  } else if (row.status === "active") {
    el.classList.add("codicon", "codicon-pulse", "active");
  } else {
    const dot = document.createElement("span");
    dot.className = `dot ${row.status}`;
    el.append(dot);
  }
  return el;
}

const STATUS_TEXT = { running: "動作中", unread: "未読", active: "動いていそう", done: "終了" } as const;

function rowElement(row: Row, index: number): HTMLElement {
  const el = document.createElement("div");
  el.id = `row-${index}`;
  el.className = `row ${row.kind}`;
  el.setAttribute("role", "option");
  el.dataset.key = row.key;
  el.title = row.tooltip;
  const context: RowContext = { webviewSection: row.kind, path: row.path, preventDefaultContextMenuItems: true };
  el.dataset.vscodeContext = JSON.stringify(context);
  el.setAttribute("aria-label", row.kind === "session" ? `${row.label}、${STATUS_TEXT[row.status]}` : row.label);

  const label = document.createElement("span");
  label.className = "label";
  label.textContent = row.label;
  el.append(icon(row), label);
  if (row.kind === "session" && row.age) {
    const age = document.createElement("span");
    age.className = "age";
    age.textContent = row.age;
    el.append(age);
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

function render(state: ToWebview): void {
  rows = state.rows;
  message.hidden = !state.message;
  message.textContent = state.message ?? "";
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
  open(row);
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
    case "Enter":
    case " ":
      open(rows[index]);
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
