import { describe, expect, it } from "vitest";
import { renderHtml } from "../../src/html";

const html = renderHtml({
  cspSource: "https://file+.vscode-resource.vscode-cdn.net",
  nonce: "abc123",
  scriptUri: "https://file+.vscode-resource.vscode-cdn.net/ext/dist/webview.js",
  styleUri: "https://file+.vscode-resource.vscode-cdn.net/ext/dist/sidebar.css",
  codiconUri: "https://file+.vscode-resource.vscode-cdn.net/ext/dist/codicons/codicon.css",
});

describe("renderHtml", () => {
  it("allows only the nonce'd script and the extension's own styles and fonts", () => {
    const csp = /Content-Security-Policy" content="([^"]+)"/.exec(html)?.[1];
    expect(csp).toBe(
      "default-src 'none'; style-src https://file+.vscode-resource.vscode-cdn.net; " +
        "font-src https://file+.vscode-resource.vscode-cdn.net; script-src 'nonce-abc123'",
    );
  });

  it("loads exactly one script, with the nonce", () => {
    expect(html.match(/<script/g)).toHaveLength(1);
    expect(html).toContain('<script nonce="abc123" src="https://file+.vscode-resource.vscode-cdn.net/ext/dist/webview.js">');
  });

  it("references nothing outside the extension", () => {
    const urls = html.match(/(?:src|href)="([^"]+)"/g) ?? [];
    expect(urls.every((u) => u.includes("vscode-resource"))).toBe(true);
  });
});
