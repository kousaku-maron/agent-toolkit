// Pure: the webviews' HTML shell. Their scripts draw the rest.
import { UI } from "./ui-text";

export interface HtmlParts {
  /** `webview.cspSource` */
  readonly cspSource: string;
  readonly nonce: string;
  readonly scriptUri: string;
  readonly styleUri: string;
  readonly codiconUri: string;
  readonly lang: string;
  /** Static markup the script fills in. */
  readonly body: string;
}

/** Shown until the first load settles. */
export const LOADING_TEXT = UI.loading;

/** The Repositories view's body: rows are drawn by dist/webview.js. The message starts as the loading line, so the view is not blank before the first state. */
export const SESSIONS_BODY = `<div id="list" role="tree" tabindex="0" aria-label="Repositories"></div>
<p id="message"><span class="codicon codicon-loading spin" aria-hidden="true"></span> ${LOADING_TEXT}</p>`;

/** The Explorer section's body: drawn by dist/changes.js. */
export const CHANGES_BODY = `<main id="root" aria-label="Orca Build"></main>`;

export function renderHtml(p: HtmlParts): string {
  const csp = [
    "default-src 'none'",
    `style-src ${p.cspSource}`,
    `font-src ${p.cspSource}`,
    `script-src 'nonce-${p.nonce}'`,
  ].join("; ");
  return `<!DOCTYPE html>
<html lang="${p.lang}">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="${p.codiconUri}">
<link rel="stylesheet" href="${p.styleUri}">
</head>
<body>
${p.body}
<script nonce="${p.nonce}" src="${p.scriptUri}"></script>
</body>
</html>`;
}
