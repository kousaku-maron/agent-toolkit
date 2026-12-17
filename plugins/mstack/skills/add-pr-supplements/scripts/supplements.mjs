#!/usr/bin/env node
// Gathers what a PR's supplement comments are written from, and posts the finished ones.
//
//   node supplements.mjs collect [--pr NUMBER|URL] [--repo OWNER/NAME] [--config FILE] [--out DIR]
//   node supplements.mjs post --pr NUMBER|URL [--repo OWNER/NAME] [--config FILE] FILE...
//
// A supplement is a conversation comment by the gh user whose first line is a permalink
// (https://github.com/<org>/<repo>/blob/<head sha>/...). The newest one marks how far the PR is covered.
// collect writes the PR, the range since that supplement, the discussion, matching agent sessions,
// and Orca items into --out. It only reads. post refuses unless the settings say `mode: post`.
import { spawnSync } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { homedir, tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { parseArgs } from "node:util"

const CONFIG = ".agents/pr-supplements.md"
const MODES = ["draft", "post"]
const PR_FIELDS = "number,url,title,body,author,baseRefName,headRefName,headRefOid,createdAt,commits"
const MESSAGE_LIMIT = 4000
const DAY = 24 * 60 * 60 * 1000

function fail(message) {
  console.error(message)
  process.exit(1)
}

function run(cmd, args, opts = {}) {
  return spawnSync(cmd, args, { encoding: "utf8", maxBuffer: 256 * 1024 * 1024, ...opts })
}

function gh(args, input) {
  const r = run("gh", args, { input })
  if (r.error) fail(`Cannot start gh: ${r.error.message}`)
  if (r.status) fail(`gh ${args.slice(0, 2).join(" ")} failed: ${r.stderr.trim()}`)
  return r.stdout
}

// gh --paginate --jq '.[]' prints one JSON object per line.
const ghList = (path) => gh(["api", "--paginate", path, "--jq", ".[]"]).split("\n").filter(Boolean).map((l) => JSON.parse(l))

// Settings: --config, else .agents/pr-supplements.md at the root of the git checkout the agent started in
// (a pstack-out-of-tree wrapper's root, when it runs from one), else none.
function loadConfig(explicit, cwd = process.cwd()) {
  let path = explicit && resolve(explicit)
  if (path && !existsSync(path)) fail(`No settings file at ${path}`)
  if (!path) {
    const top = run("git", ["-C", cwd, "rev-parse", "--show-toplevel"])
    const candidate = join(top.status === 0 ? top.stdout.trim() : cwd, CONFIG)
    if (existsSync(candidate)) path = candidate
  }
  if (!path) return { path: null, mode: "draft", rules: "" }
  const text = readFileSync(path, "utf8")
  const match = text.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/)
  const settings = {}
  for (const line of (match ? match[1] : "").split(/\r?\n/)) {
    if (!line.trim() || line.trim().startsWith("#")) continue
    const kv = line.match(/^([A-Za-z-]+):\s*(.*?)\s*$/)
    if (!kv) fail(`${path}: cannot read the frontmatter line "${line}"`)
    settings[kv[1]] = kv[2]
  }
  for (const key of Object.keys(settings)) {
    if (key !== "mode") fail(`${path}: unknown setting "${key}". The frontmatter holds only mode; write other rules in the body.`)
  }
  const mode = settings.mode ?? "draft"
  if (!MODES.includes(mode)) fail(`${path}: mode must be draft or post, not "${mode}"`)
  return { path, mode, rules: (match ? text.slice(match[0].length) : text).trim() }
}

function loadPr(values) {
  const args = ["pr", "view"]
  if (values.pr) args.push(values.pr)
  if (values.repo) args.push("-R", values.repo)
  const pr = JSON.parse(gh([...args, "--json", PR_FIELDS]))
  const m = pr.url.match(/^https:\/\/github\.com\/([^/]+\/[^/]+)\/pull\/\d+$/)
  if (!m) fail(`Unexpected PR URL: ${pr.url}`)
  pr.repo = m[1]
  return pr
}

const permalinkRe = (repo) => new RegExp(`^https://github\\.com/${repo.replace(/[.]/g, "\\.")}/blob/([0-9a-f]{40})/`)

// The newest conversation comment by `viewer` whose first non-empty line is a permalink into `repo`.
function lastSupplement(talk, viewer, repo) {
  const re = permalinkRe(repo)
  let last = null
  for (const c of talk) {
    if (c.kind !== "comment" || c.author !== viewer) continue
    const m = (c.text.split("\n").find((l) => l.trim()) ?? "").trim().match(re)
    if (m && (!last || c.at > last.at)) last = { sha: m[1], at: c.at, url: c.url }
  }
  return last
}

// The commits after the supplement: those after its sha, or, when a rebase dropped that sha,
// those authored after the comment.
function commitsSince(commits, since) {
  if (!since) return { from: 0, how: "first supplement: the whole PR" }
  const i = commits.findIndex((c) => c.oid === since.sha)
  if (i >= 0) return { from: i + 1, how: `after ${since.sha.slice(0, 7)}, the commit the last supplement links to` }
  const j = commits.findIndex((c) => c.authoredDate > since.at)
  return {
    from: j < 0 ? commits.length : j,
    how: `the last supplement links to ${since.sha.slice(0, 7)}, which is no longer in the PR, so: commits authored after ${since.at}`,
  }
}

function discussion(pr) {
  const at = (x) => x.created_at ?? x.submitted_at
  const items = [{ kind: "pr-body", author: pr.author?.login, at: pr.createdAt, url: pr.url, text: pr.body ?? "" }]
  for (const c of ghList(`repos/${pr.repo}/issues/${pr.number}/comments`)) {
    items.push({ kind: "comment", author: c.user?.login, at: at(c), url: c.html_url, text: c.body ?? "" })
  }
  for (const r of ghList(`repos/${pr.repo}/pulls/${pr.number}/reviews`)) {
    if (!r.body) continue
    items.push({ kind: `review (${r.state})`, author: r.user?.login, at: at(r), url: r.html_url, commit: r.commit_id, text: r.body })
  }
  for (const c of ghList(`repos/${pr.repo}/pulls/${pr.number}/comments`)) {
    items.push({
      kind: c.in_reply_to_id ? "review-reply" : "review-comment",
      author: c.user?.login,
      at: at(c),
      url: c.html_url,
      path: c.path,
      line: c.line ?? c.original_line,
      commit: c.original_commit_id,
      replyTo: c.in_reply_to_id,
      id: c.id,
      text: c.body ?? "",
    })
  }
  return items.sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0))
}


const clip = (s) => (s.length > MESSAGE_LIMIT ? `${s.slice(0, MESSAGE_LIMIT)}\n[... ${s.length - MESSAGE_LIMIT} more characters]` : s)

function* jsonl(file) {
  for (const line of readFileSync(file, "utf8").split("\n")) {
    if (!line) continue
    try {
      yield JSON.parse(line)
    } catch {
      // A line cut off by a session that is still writing.
    }
  }
}

function filesUnder(dir, keep, depth) {
  if (!existsSync(dir)) return []
  const out = []
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name)
    if (e.isDirectory() && depth > 0) out.push(...filesUnder(p, keep, depth - 1))
    else if (e.isFile() && keep(e.name)) out.push(p)
  }
  return out
}

function originMatches(cwd, repo) {
  const r = run("git", ["-C", cwd, "remote", "-v"])
  if (r.status !== 0) return null
  return new RegExp(`github\\.com[:/]${repo.toLowerCase().replace(/[.]/g, "\\.")}(\\.git)?\\s`).test(r.stdout.toLowerCase())
}

// Each harness reads its files into { id, cwd, branches, messages: [{ role, at, text }] }.
const HARNESSES = [
  {
    name: "Claude Code",
    // ~/.claude/projects/<cwd with every non-alphanumeric character as ->/<session id>.jsonl.
    // Every line carries cwd and gitBranch; subagent transcripts sit in <session id>/subagents/.
    files: (env) => filesUnder(join(env.CLAUDE_CONFIG_DIR || join(homedir(), ".claude"), "projects"), (n) => n.endsWith(".jsonl"), 1),
    read(file) {
      const s = { id: file.replace(/^.*\//, "").replace(/\.jsonl$/, ""), cwd: null, branches: new Set(), messages: [] }
      for (const o of jsonl(file)) {
        if (o.cwd) s.cwd = o.cwd
        if (o.gitBranch) s.branches.add(o.gitBranch)
        if ((o.type !== "user" && o.type !== "assistant") || o.isSidechain || o.isMeta) continue
        const content = o.message?.content
        const text = typeof content === "string" ? content : (content ?? []).filter((c) => c.type === "text").map((c) => c.text).join("\n")
        if (text.trim()) s.messages.push({ role: o.type, at: o.timestamp, text })
      }
      return s
    },
  },
  {
    name: "Codex",
    // $CODEX_HOME/{sessions/YYYY/MM/DD,archived_sessions}/rollout-*.jsonl, per openai/codex codex-rs/rollout.
    // The first line is session_meta with cwd and git.branch; messages are response_item lines of type message.
    files: (env) => {
      const home = env.CODEX_HOME || join(homedir(), ".codex")
      const keep = (n) => n.startsWith("rollout-") && n.endsWith(".jsonl")
      return [...filesUnder(join(home, "sessions"), keep, 3), ...filesUnder(join(home, "archived_sessions"), keep, 3)]
    },
    read(file) {
      const s = { id: file.replace(/^.*\//, "").replace(/\.jsonl$/, ""), cwd: null, branches: new Set(), messages: [] }
      for (const o of jsonl(file)) {
        const p = o.payload ?? {}
        if (o.type === "session_meta") {
          s.cwd = p.cwd ?? null
          if (p.git?.branch) s.branches.add(p.git.branch)
        } else if (o.type === "response_item" && p.type === "message" && (p.role === "user" || p.role === "assistant")) {
          const text = (p.content ?? []).filter((c) => c.type === "input_text" || c.type === "output_text").map((c) => c.text).join("\n")
          if (text.trim()) s.messages.push({ role: p.role, at: o.timestamp, text })
        }
      }
      return s
    },
  },
]

// A session belongs to the PR when it ran on the head branch in a checkout of the PR's repository,
// or when it names the PR's URL or its head branch (a wrapper session runs at the wrapper's root).
function sessionMatch(raw, s, pr, branchToken) {
  if (raw.includes(pr.url)) return "names the PR URL"
  if (s.branches.has(pr.headRefName)) {
    if (!s.cwd || !existsSync(s.cwd)) return `ran on branch ${pr.headRefName}; its folder is gone, so the repository is unchecked`
    if (originMatches(s.cwd, pr.repo)) return `ran on branch ${pr.headRefName} in a checkout of ${pr.repo}`
  }
  if (branchToken && branchToken.test(raw.replace(/"(gitBranch|branch)":"[^"]*"/g, ""))) return `names branch ${pr.headRefName}`
  return null
}

function sessions(pr, outDir, env = process.env) {
  const since = Date.parse(pr.commits[0]?.authoredDate ?? pr.createdAt) - 2 * DAY
  const generic = pr.headRefName === pr.baseRefName || ["main", "master", "develop"].includes(pr.headRefName)
  const esc = pr.headRefName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const branchToken = generic ? null : new RegExp(`(^|[^A-Za-z0-9._/-])${esc}($|[^A-Za-z0-9._/-])`)
  const found = []
  mkdirSync(join(outDir, "sessions"), { recursive: true })
  for (const h of HARNESSES) {
    for (const file of h.files(env)) {
      if (statSync(file).mtimeMs < since) continue
      const raw = readFileSync(file, "utf8")
      if (!raw.includes(pr.headRefName) && !raw.includes(pr.url)) continue
      const s = h.read(file)
      const why = sessionMatch(raw, s, pr, branchToken)
      if (!why || !s.messages.length) continue
      const name = `${h.name.toLowerCase().replace(/\W+/g, "-")}-${s.id}.md`
      const body = s.messages.map((m) => `### ${m.role} ${m.at ?? ""}\n\n${clip(m.text)}\n`).join("\n")
      writeFileSync(join(outDir, "sessions", name), `# ${h.name} session ${s.id}\n\n- file: ${file}\n- cwd: ${s.cwd}\n- matched: ${why}\n\n${body}`)
      found.push({ harness: h.name, file: `sessions/${name}`, matched: why, messages: s.messages.length })
    }
  }
  return found
}


function orcaItems(pr) {
  const call = (...args) => {
    const r = run("orca", [...args, "--json"])
    if (r.error) return { skipped: "orca is not installed" }
    let o
    try {
      o = JSON.parse(r.stdout)
    } catch {
      return { skipped: `orca ${args.slice(0, 3).join(" ")} printed no JSON` }
    }
    return o.ok ? o.result : { skipped: `orca ${args.slice(0, 3).join(" ")}: ${o.error?.message}` }
  }
  const bots = call("bot", "list")
  if (bots.skipped) return bots
  const items = []
  for (const bot of bots.bots ?? []) {
    const list = call("bot", "item", "list", "--bot", bot.id, "--all", "--link", pr.url)
    for (const item of list.items ?? []) {
      const shown = call("bot", "item", "show", item.uid)
      const events = (shown.events ?? [])
        .map((e) => ({ at: new Date(e.at).toISOString(), kind: e.kind, text: e.data?.text ?? e.data?.ask?.context }))
        .filter((e) => e.text)
      items.push({ bot: bot.name, title: item.title, status: item.status, description: item.description, doneMeans: item.doneMeans, events })
    }
  }
  return { items }
}


function collect(values) {
  const config = loadConfig(values.config)
  const pr = loadPr(values)
  const viewer = gh(["api", "user", "--jq", ".login"]).trim()
  const talk = discussion(pr)
  const since = lastSupplement(talk, viewer, pr.repo)
  const range = commitsSince(pr.commits, since)
  const commits = pr.commits.slice(range.from)
  const out = resolve(values.out ?? mkdtempSync(join(tmpdir(), `pr-supplements-${pr.number}-`)))
  mkdirSync(out, { recursive: true })

  let diff = ""
  if (commits.length && range.from === 0) diff = gh(["pr", "diff", String(pr.number), "-R", pr.repo])
  else if (commits.length) {
    const base = pr.commits[range.from - 1].oid
    diff = gh(["api", `repos/${pr.repo}/compare/${base}...${pr.headRefOid}`, "-H", "Accept: application/vnd.github.diff"])
  }
  writeFileSync(join(out, "range.diff"), diff)

  const found = sessions(pr, out)
  const orca = orcaItems(pr)
  const context = {
    pr: { repo: pr.repo, number: pr.number, url: pr.url, title: pr.title, base: pr.baseRefName, head: pr.headRefName, headSha: pr.headRefOid },
    viewer,
    settings: config,
    since: since ? { ...since, how: range.how } : { how: range.how },
    commits: commits.map((c) => ({ sha: c.oid, authored: c.authoredDate, committed: c.committedDate, headline: c.messageHeadline, body: c.messageBody })),
    discussion: talk,
    sessions: found,
    orca,
  }
  writeFileSync(join(out, "context.json"), `${JSON.stringify(context, null, 2)}\n`)

  console.log(`PR: ${pr.url} (head ${pr.headRefOid.slice(0, 7)})`)
  console.log(`Settings: ${config.path ?? "none, so the defaults"}; mode: ${config.mode}`)
  console.log(`Range: ${range.how}; ${commits.length} commit(s)`)
  console.log(`Discussion: ${talk.length} item(s); sessions: ${found.length}; Orca items: ${orca.items ? orca.items.length : `skipped (${orca.skipped})`}`)
  console.log(`Written to ${out}: context.json, range.diff${found.length ? ", sessions/" : ""}`)
}

function post(values, files) {
  const config = loadConfig(values.config)
  if (config.mode !== "post") fail(`Not posting: the settings (${config.path ?? "none"}) say mode: ${config.mode}. Show the drafts instead.`)
  if (!values.pr) fail("post needs --pr")
  if (!files.length) fail("post needs at least one file")
  const pr = loadPr(values)
  const re = permalinkRe(pr.repo)
  const bodies = files.map((f) => {
    const body = readFileSync(f, "utf8").trim()
    const m = (body.split("\n").find((l) => l.trim()) ?? "").trim().match(re)
    if (!m) fail(`${f}: the first line must be a permalink https://github.com/${pr.repo}/blob/<sha>/...`)
    if (m[1] !== pr.headRefOid) fail(`${f}: the permalink names ${m[1].slice(0, 7)}, but the head is now ${pr.headRefOid.slice(0, 7)}. Collect again.`)
    return body
  })
  for (const body of bodies) {
    const url = gh(["pr", "comment", String(pr.number), "-R", pr.repo, "--body-file", "-"], body)
    console.log(url.trim())
  }
}

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { pr: { type: "string" }, repo: { type: "string" }, config: { type: "string" }, out: { type: "string" } },
})
const [command, ...files] = positionals
if (command === "collect") collect(values)
else if (command === "post") post(values, files)
else fail("Usage: supplements.mjs collect|post [--pr NUMBER|URL] [--repo OWNER/NAME] [--config FILE] [--out DIR] [FILE...]")
