// Pure: the sidebar webview's HTML shell. Rows are drawn by dist/webview.js.

export interface HtmlParts {
  /** `webview.cspSource` */
  readonly cspSource: string;
  readonly nonce: string;
  readonly scriptUri: string;
  readonly styleUri: string;
  readonly codiconUri: string;
}

export function renderHtml(p: HtmlParts): string {
  const csp = [
    "default-src 'none'",
    `style-src ${p.cspSource}`,
    `font-src ${p.cspSource}`,
    `script-src 'nonce-${p.nonce}'`,
  ].join("; ");
  return `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="${p.codiconUri}">
<link rel="stylesheet" href="${p.styleUri}">
</head>
<body>
<div id="list" role="listbox" tabindex="0" aria-label="Repositories"></div>
<p id="message" hidden></p>
<script nonce="${p.nonce}" src="${p.scriptUri}"></script>
</body>
</html>`;
}
