// Runs inside the Explorer section's webview: the Viewed progress and Search in Changes.
import type { FromChanges, SearchMatch, SearchQuery, SearchState, ToChanges } from "../changes/protocol";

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

const search = el("section", "block");
const searchHeading = el("h2", undefined, "Search in Changes");
const searchBox = el("div", "search-box");
const input = el("input", "search-input");
input.type = "text";
input.placeholder = "Search changed lines";
input.setAttribute("aria-label", "Search changed lines");
input.spellcheck = false;
type Toggle = "matchCase" | "regex" | "includeDeleted";
const TOGGLES: { key: Toggle; icon: string; title: string }[] = [
  { key: "matchCase", icon: "case-sensitive", title: "Match Case" },
  { key: "regex", icon: "regex", title: "Use Regular Expression" },
  { key: "includeDeleted", icon: "diff-removed", title: "Include Deleted Lines" },
];
const toggles = TOGGLES.map(({ key, icon, title }) => {
  const button = el("button", "toggle");
  button.type = "button";
  button.title = title;
  button.setAttribute("aria-label", title);
  button.setAttribute("aria-pressed", "false");
  button.dataset.toggle = key;
  const glyph = el("span", `codicon codicon-${icon}`);
  glyph.setAttribute("aria-hidden", "true");
  button.append(glyph);
  return button;
});
searchBox.append(input, ...toggles);
const searchLine = el("p", "line muted");
searchLine.setAttribute("aria-live", "polite");
const notes = el("div", "notes");
const results = el("div", "results");
results.setAttribute("role", "list");
results.setAttribute("aria-label", "Changed lines");
search.append(searchHeading, searchBox, searchLine, notes, results);

const message = el("p", "line muted");
const comments = el("p", "line comments");
const commentsIcon = el("span", "codicon codicon-comment");
commentsIcon.setAttribute("aria-hidden", "true");
const commentsText = el("span");
comments.append(commentsIcon, commentsText);

function renderComments(text: string | undefined): void {
  comments.hidden = !text;
  commentsText.textContent = text ?? "";
}

function render(next: ToChanges): void {
  if (next.type === "message") {
    message.textContent = next.message;
    root.replaceChildren(message, comments);
    renderComments(next.comments);
    return;
  }
  if (root.firstChild !== viewed) root.replaceChildren(viewed, comments, search);
  renderComments(next.comments);
  const v = next.viewed;
  viewedFolder.textContent = next.folder ? ` · ${next.folder}` : "";
  viewed.hidden = v.kind === "hidden";
  bar.hidden = v.kind !== "progress";
  if (v.kind === "progress") barFill.style.width = `${(100 * v.viewed) / v.total}%`;
  viewedLine.textContent = v.kind === "hidden" ? "" : v.text;
  viewedLine.className = `line ${v.kind === "note" ? "muted" : "plain"}`;
  renderSearch(next.search);
}

let query: SearchQuery | undefined;
/** The results drawn, as JSON: state messages repeat for unrelated changes, and redrawing loses focus. */
let drawn = "";
let shownMatches: { repoPath: string; match: SearchMatch }[] = [];

function renderSearch(s: SearchState): void {
  // The extension keeps the query while the view is hidden; a new webview starts from it.
  if (!query) {
    query = s.query;
    input.value = query.query;
  }
  for (const button of toggles) button.setAttribute("aria-pressed", String(query[button.dataset.toggle as Toggle]));
  input.disabled = s.disabled !== undefined;
  for (const button of toggles) button.disabled = input.disabled;
  const r = s.results;
  searchLine.textContent =
    s.disabled ??
    (r.kind === "searching"
      ? "Searching…"
      : r.kind === "error"
        ? r.message
        : r.kind === "results"
          ? r.total === 0
            ? "No results in changed lines."
            : r.truncated
              ? `Showing first ${r.total} results.`
              : `${r.total} ${r.total === 1 ? "result" : "results"} in ${r.files.length} ${r.files.length === 1 ? "file" : "files"}`
          : "");
  searchLine.className = `line ${r.kind === "error" && !s.disabled ? "error" : "muted"}`;
  searchLine.hidden = searchLine.textContent === "";
  if (r.kind === "searching") return;
  const json = s.disabled || r.kind !== "results" ? "" : JSON.stringify(r);
  if (json === drawn) return;
  drawn = json;
  notes.replaceChildren(...(r.kind === "results" && !s.disabled ? r.notes.map((n) => el("p", "line muted", n)) : []));
  shownMatches = [];
  results.replaceChildren();
  if (r.kind !== "results" || s.disabled) return;
  for (const file of r.files) {
    const slash = file.repoPath.lastIndexOf("/");
    const header = el("div", "file");
    header.setAttribute("role", "presentation");
    header.title = file.repoPath;
    header.append(
      el("span", "name", file.repoPath.slice(slash + 1)),
      el("span", "dir", slash > 0 ? file.repoPath.slice(0, slash) : ""),
      el("span", "count", String(file.matches.length)),
    );
    results.append(header);
    for (const match of file.matches) {
      const row = el("button", `match ${match.side}`);
      row.type = "button";
      row.setAttribute("role", "listitem");
      row.dataset.index = String(shownMatches.length);
      row.title = match.side === "deleted" ? `Deleted line ${match.line} (base)` : `Line ${match.line}`;
      shownMatches.push({ repoPath: file.repoPath, match });
      const text = el("span", "text");
      let at = 0;
      for (const [start, end] of match.ranges) {
        text.append(match.text.slice(at, start), el("mark", undefined, match.text.slice(start, end)));
        at = end;
      }
      text.append(match.text.slice(at));
      row.append(el("span", "num", match.side === "deleted" ? `−${match.line}` : String(match.line)), text);
      results.append(row);
    }
  }
}

let typing: ReturnType<typeof setTimeout> | undefined;

function sendQuery(): void {
  clearTimeout(typing);
  if (!query) return;
  query = { ...query, query: input.value };
  vscode.postMessage({ type: "search", query });
}

input.addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(sendQuery, 250);
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter") sendQuery();
  else if (event.key === "ArrowDown") results.querySelector<HTMLButtonElement>(".match")?.focus();
});

for (const button of toggles) {
  button.addEventListener("click", () => {
    if (!query) return;
    const key = button.dataset.toggle as Toggle;
    query = { ...query, [key]: !query[key] };
    button.setAttribute("aria-pressed", String(query[key]));
    sendQuery();
  });
}

results.addEventListener("click", (event) => {
  const row = (event.target as HTMLElement).closest<HTMLButtonElement>(".match");
  const shown = row && shownMatches[Number(row.dataset.index)];
  if (!shown) return;
  const { side, line, column } = shown.match;
  vscode.postMessage({ type: "open", repoPath: shown.repoPath, side, line, column });
});

// Up and down move through the results; up from the first goes back to the input.
results.addEventListener("keydown", (event) => {
  const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
  if (!step) return;
  event.preventDefault();
  const rows = [...results.querySelectorAll<HTMLButtonElement>(".match")];
  const at = rows.indexOf(document.activeElement as HTMLButtonElement);
  const next = rows[at + step];
  if (next) next.focus();
  else if (step < 0) input.focus();
});

window.addEventListener("message", (event: MessageEvent<ToChanges>) => {
  if (event.data?.type === "state" || event.data?.type === "message") render(event.data);
});

vscode.postMessage({ type: "ready" });
