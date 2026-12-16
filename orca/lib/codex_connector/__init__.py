"""Call the apps connected to Codex (Notion, Slack, ...) without running a model.

Talks JSON-RPC over stdio to `codex app-server`: initialize, mcpServerStatus/list,
thread/start (ephemeral), then mcpServer/tool/call on the "codex_apps" server.
No model runs and no tokens are spent.

This module holds no policy. A caller decides which tools may be called and
which writes are allowed, and passes both to `main` (or checks them itself
before `AppServer.call_tool`).

    from codex_connector import AppServer
    with AppServer(codex_home="/path/to/codex-home") as s:
        s.links("notion")
        s.call_tool("notion.fetch", {"id": "...", "link_id": "..."})
"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

APPS_SERVER = "codex_apps"


class ConnectorError(Exception):
    """Codex could not be started or answered with an error."""


class ToolError(ConnectorError):
    """The tool ran and reported an error, such as a page that does not exist."""


class AppServer:
    def __init__(self, codex_home=None, codex_bin=None, client_name="codex-connector", timeout=90):
        env = dict(os.environ)
        if codex_home:
            env["CODEX_HOME"] = os.path.expanduser(codex_home)
        cmd = [codex_bin or os.environ.get("CODEX_BIN") or "codex", "app-server"]
        try:
            self._p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env)
        except OSError as e:
            raise ConnectorError(f"cannot start {cmd[0]}: {e}") from e
        self._timeout = timeout
        self._q = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._n = 0
        self._thread = None
        try:
            self._request("initialize", {"clientInfo": {"name": client_name, "version": "1"}})
            self._send({"jsonrpc": "2.0", "method": "initialized"})
            self.tools = {}
            for sv in self._request("mcpServerStatus/list", {}).get("data", []):
                if sv.get("name") == APPS_SERVER:
                    self.tools = sv.get("tools") or {}
        except Exception:
            self.close()
            raise

    def _read(self):
        for line in self._p.stdout:
            self._q.put(line)
        self._q.put(None)

    def _send(self, message):
        try:
            self._p.stdin.write(json.dumps(message) + "\n")
            self._p.stdin.flush()
        except (BrokenPipeError, ValueError) as e:
            raise ConnectorError("codex app-server is not running") from e

    def _request(self, method, params):
        """Sends one request and returns its result; a JSON-RPC error raises ConnectorError."""
        self._n += 1
        rid = self._n
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        end = time.time() + self._timeout
        while time.time() < end:
            try:
                line = self._q.get(timeout=1)
            except queue.Empty:
                continue
            if line is None:
                raise ConnectorError(f"codex app-server exited during {method}")
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("id") != rid:
                continue
            if "error" in m:
                raise ConnectorError(f"{method}: {json.dumps(m['error'], ensure_ascii=False)}")
            return m.get("result") or {}
        raise ConnectorError(f"{method}: no answer in {self._timeout}s")

    def app_tools(self, app):
        """{tool name: tool description} for one app, such as "notion"."""
        return {n: t for n, t in self.tools.items() if n.startswith(app + ".")}

    def links(self, app):
        """The accounts linked for an app: dicts with link_id, link_name, profile_workspace_name.

        Codex lists them in the description of each tool's link_id argument."""
        for t in self.app_tools(app).values():
            prop = (t.get("inputSchema") or {}).get("properties", {}).get("link_id")
            if prop and "[" in prop.get("description", ""):
                d = prop["description"]
                try:
                    return json.loads(d[d.index("["):d.rindex("]") + 1])
                except ValueError:
                    continue
        return []

    def _call(self, tool, args):
        if self._thread is None:
            started = self._request("thread/start", {"ephemeral": True, "cwd": tempfile.gettempdir()})
            self._thread = started["thread"]["id"]
        r = self._request("mcpServer/tool/call", {"threadId": self._thread, "server": APPS_SERVER,
                                                   "tool": tool, "arguments": args})
        text = "".join(c.get("text", "") for c in r.get("content", []))
        if r.get("isError"):
            raise ToolError(f"{tool}: {text[:500]}")
        return text, r.get("structuredContent")

    def call_tool(self, tool, args):
        """Calls a codex_apps tool and returns its text content; a tool error raises ToolError."""
        return self._call(tool, args)[0]

    def call_tool_structured(self, tool, args):
        """Calls a codex_apps tool and returns its structuredContent, such as the download_url of a file a tool
        read; a tool error, or an answer with none, raises ToolError."""
        structured = self._call(tool, args)[1]
        if not isinstance(structured, dict):
            raise ToolError(f"{tool}: no structuredContent in its answer")
        return structured

    def close(self):
        if self._p.poll() is None:
            self._p.terminate()
            try:
                self._p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._p.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def resolve_link(server, app, name):
    """The link_id of the account whose link_name is `name` (case-insensitive), or None."""
    for link in server.links(app):
        if str(link.get("link_name", "")).lower() == name.lower():
            return link.get("link_id")
    return None


USAGE = """usage:
  {prog} links <app>                                   accounts linked for an app (link_id, name, workspace)
  {prog} tools <app>                                   tools of an app that this command allows, with argument names
  {prog} call <app>.<tool> --link NAME [--args JSON]   call an allowed tool; prints its text content
options: --codex-home DIR (default: $CODEX_HOME, else Codex's own default)
"""


def main(argv, allowed_tools=frozenset(), guard=None, prog="codex_connector"):
    """A links/tools/call command line. `call` runs only tools in `allowed_tools`; `guard(server, tool, args)`
    returns a refusal message or None and runs before every call. Returns the exit code."""
    opts, rest = {}, []
    it = iter(argv)
    for a in it:
        if a in ("--link", "--args", "--codex-home"):
            opts[a] = next(it, "")
        else:
            rest.append(a)
    if len(rest) != 2 or rest[0] not in ("links", "tools", "call"):
        sys.stderr.write(USAGE.format(prog=prog))
        return 2
    cmd, target = rest
    if cmd == "call" and target not in allowed_tools:
        print(f"refused: {target} is not allowed (allowed: {', '.join(sorted(allowed_tools)) or 'none'})",
              file=sys.stderr)
        return 3
    try:
        args = json.loads(opts.get("--args") or "{}")
    except ValueError as e:
        print(f"--args is not JSON: {e}", file=sys.stderr)
        return 2
    try:
        with AppServer(codex_home=opts.get("--codex-home"), client_name=prog) as s:
            if cmd == "links":
                for link in s.links(target):
                    print(json.dumps({k: link.get(k) for k in ("link_id", "link_name", "profile_workspace_name")},
                                     ensure_ascii=False))
                return 0
            if cmd == "tools":
                for name, t in sorted(s.app_tools(target).items()):
                    if name in allowed_tools:
                        props = [k for k in (t.get("inputSchema") or {}).get("properties", {}) if k != "link_id"]
                        print(f"{name}({', '.join(props)})")
                return 0
            app = target.split(".", 1)[0]
            if not opts.get("--link"):
                print("call needs --link NAME (see the links command)", file=sys.stderr)
                return 2
            link_id = resolve_link(s, app, opts["--link"])
            if not link_id:
                print(f"no {app} link named {opts['--link']!r}", file=sys.stderr)
                return 2
            args["link_id"] = link_id
            refusal = guard(s, target, args) if guard else None
            if refusal:
                print("refused: " + refusal, file=sys.stderr)
                return 3
            print(s.call_tool(target, args))
            return 0
    except ConnectorError as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
