import { describe, expect, it } from "vitest";
import { CHANGES_BODY, LOADING_TEXT, renderHtml, SESSIONS_BODY } from "../../src/html";

const RES = "https://file+.vscode-resource.vscode-cdn.net";

describe.each([
  { name: "Repositories", script: "webview.js", style: "sidebar.css", body: SESSIONS_BODY, lang: "ja" },
  { name: "Explorer section", script: "changes.js", style: "changes.css", body: CHANGES_BODY, lang: "en" },
])("renderHtml ($name)", ({ script, style, body, lang }) => {
  const html = renderHtml({
    cspSource: RES,
    nonce: "abc123",
    scriptUri: `${RES}/ext/dist/${script}`,
    styleUri: `${RES}/ext/dist/${style}`,
    codiconUri: `${RES}/ext/dist/codicons/codicon.css`,
    lang,
    body,
  });

  it("allows only the nonce'd script and the extension's own styles and fonts", () => {
    const csp = /Content-Security-Policy" content="([^"]+)"/.exec(html)?.[1];
    expect(csp).toBe(`default-src 'none'; style-src ${RES}; font-src ${RES}; script-src 'nonce-abc123'`);
  });

  it("loads exactly one script, with the nonce", () => {
    expect(html.match(/<script/g)).toHaveLength(1);
    expect(html).toContain(`<script nonce="abc123" src="${RES}/ext/dist/${script}">`);
  });

  it("references nothing outside the extension", () => {
    const urls = html.match(/(?:src|href)="([^"]+)"/g) ?? [];
    expect(urls.every((u) => u.includes("vscode-resource"))).toBe(true);
  });

  it("has the view's body and language", () => {
    expect(html).toContain(body);
    expect(html).toContain(`<html lang="${lang}">`);
  });
});

describe("SESSIONS_BODY", () => {
  it("shows the loading line before any script runs", () => {
    expect(SESSIONS_BODY).toContain("Orca を読み込んでいます…");
    expect(SESSIONS_BODY).toContain(LOADING_TEXT);
    expect(SESSIONS_BODY).toMatch(/<p id="message">[^]*codicon-loading spin/);
  });
});
