#!/usr/bin/env node
// Gathers what a PR's supplement comments are written from, and posts the finished ones.
//
//   node supplements.mjs collect [--pr NUMBER|URL] [--repo OWNER/NAME] [--config FILE] [--out DIR]
//   node supplements.mjs post --pr NUMBER|URL [--repo OWNER/NAME] [--config FILE] FILE...
//   node supplements.mjs around SESSION.jsonl TEXT
import { spawnSync } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { homedir, tmpdir } from "node:os"
import { basename, dirname, join, resolve } from "node:path"
import { parseArgs } from "node:util"

const CONFIG = ".agents/pr-supplements.md"
const MODES = ["draft", "post"]
const PR_FIELDS = "number,url,title,body,author,baseRefName,headRefName,headRefOid,createdAt,commits"
const MESSAGE_LIMIT = 4000
const AROUND = 3
// A turn that ran this skill names the PR too, but its talk is about supplements, not the change.
const SELF = /add-pr-supplements|supplements\.mjs/
const AROUND_CHARS = 1500
const DAY = 24 * 60 * 60 * 1000

function fail(message) {
  console.error(message)
  process.exit(1)
}

function run(cmd, args, opts = {}) {
  return spawnSync(cmd, args, { encoding: "utf8", maxBuffer: 256 * 1024 * 1024, ...opts })
}

function gh(args) {
  const r = run("gh", args)
  if (r.error) fail(`Cannot start gh: ${r.error.message}`)
  if (r.status) fail(`gh ${args.slice(0, 2).join(" ")} failed: ${r.stderr.trim()}`)
  return r.stdout
}

// gh --paginate --jq '.[]' prints one JSON object per line.
const ghList = (path) => gh(["api", "--paginate", path, "--jq", ".[]"]).split("\n").filter(Boolean).map((l) => JSON.parse(l))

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
    settings[kv[1]] = kv[2].replace(/^(["'])(.*)\1$/, "$2")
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

// The whole first line of a supplement is a permalink, so a reply that starts with a link is not one.
const permalinkRe = (repo) => new RegExp(`^https://github\\.com/${repo.replace(/[.]/g, "\\.")}/blob/([0-9a-f]{40})/\\S+$`)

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

function commitsSince(commits, since) {
  if (!since) return { from: 0, how: "first supplement: the whole PR" }
  const i = commits.findIndex((c) => c.oid === since.sha)
  if (i >= 0) return { from: i + 1, how: `after ${since.sha.slice(0, 7)}, the commit the last supplement links to` }
  return { from: 0, how: `the last supplement links to ${since.sha.slice(0, 7)}, which a rebase removed, so the whole PR` }
}

// Each connection's nodes, and a jq filter that turns them into { id, minimized, resolved, outdated } with the REST id.
const MISSABLE = {
  comments: { nodes: "databaseId isMinimized", jq: ".[] | {id: .databaseId, minimized: .isMinimized}" },
  reviews: { nodes: "databaseId isMinimized", jq: ".[] | {id: .databaseId, minimized: .isMinimized}" },
  reviewThreads: {
    nodes: "isResolved isOutdated comments(first: 100) { nodes { databaseId isMinimized } }",
    jq: ".[] | . as $t | .comments.nodes[] | {id: .databaseId, minimized: .isMinimized, resolved: $t.isResolved, outdated: $t.isOutdated}",
  },
}

// The items a reviewer reading the conversation from the top is likely to miss, by REST id.
function missableIds(pr, field) {
  const [owner, name] = pr.repo.split("/")
  const { nodes, jq } = MISSABLE[field]
  const query = `query($owner: String!, $name: String!, $number: Int!, $endCursor: String) { repository(owner: $owner, name: $name) { pullRequest(number: $number) { ${field}(first: 100, after: $endCursor) { pageInfo { hasNextPage endCursor } nodes { ${nodes} } } } } }`
  const args = ["api", "graphql", "--paginate", "-F", `owner=${owner}`, "-F", `name=${name}`, "-F", `number=${pr.number}`, "-f", `query=${query}`]
  const marks = new Map()
  for (const line of gh([...args, "--jq", `.data.repository.pullRequest.${field}.nodes | ${jq}`]).split("\n").filter(Boolean)) {
    const n = JSON.parse(line)
    const why = n.minimized ? "hidden comment" : n.resolved ? "resolved thread" : n.outdated ? "outdated thread" : null
    if (why) marks.set(n.id, why)
  }
  return marks
}

function discussion(pr) {
  const at = (x) => x.created_at ?? x.submitted_at
  const missed = { comment: missableIds(pr, "comments"), review: missableIds(pr, "reviews"), line: missableIds(pr, "reviewThreads") }
  const mark = (map, id) => (map.has(id) ? { missable: map.get(id) } : {})
  const items = [{ kind: "pr-body", author: pr.author?.login, at: pr.createdAt, url: pr.url, text: pr.body ?? "" }]
  for (const c of ghList(`repos/${pr.repo}/issues/${pr.number}/comments`)) {
    items.push({ kind: "comment", author: c.user?.login, at: at(c), url: c.html_url, text: c.body ?? "", ...mark(missed.comment, c.id) })
  }
  for (const r of ghList(`repos/${pr.repo}/pulls/${pr.number}/reviews`)) {
    if (!r.body) continue
    items.push({ kind: `review (${r.state})`, author: r.user?.login, at: at(r), url: r.html_url, commit: r.commit_id, text: r.body, ...mark(missed.review, r.id) })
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
      ...mark(missed.line, c.id),
    })
  }
  return items.sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0))
}

const clip = (s) => (s.length > MESSAGE_LIMIT ? `${s.slice(0, MESSAGE_LIMIT)}\n[... ${s.length - MESSAGE_LIMIT} more characters]` : s)

// Yields { n, line, o } for each record of a session file whose line holds the text, n being its line number in
// the file. A session file can hold NUL bytes, on a line of their own or next to a record, so they are dropped.
// Only the last line may be cut off, by a session that is still writing.
function* records(file, raw, text = "") {
  const lines = raw.split("\n").map((l) => l.replace(/^[\0\s]+|[\0\s]+$/g, ""))
  const last = lines.findLastIndex(Boolean)
  for (const [i, line] of lines.entries()) {
    if (!line || !line.includes(text)) continue
    let o
    try {
      o = JSON.parse(line)
    } catch (e) {
      if (i < last) fail(`${file}:${i + 1}: ${e.message}`)
      return
    }
    yield { n: i + 1, line, o }
  }
}

// Reads a session's records into { id, cwd, branches, messages, ownRun }. A turn runs from one user message to
// the next; every message of a turn that names this skill on any line, such as the skill's start, a
// supplements.mjs call, or its output, is left out and counted in ownRun.
function readSession(file, raw, take) {
  const s = { id: file.replace(/^.*\//, "").replace(/\.jsonl$/, ""), cwd: null, branches: new Set(), messages: [], ownRun: 0 }
  const own = new Set()
  let turn = 0
  for (const { line, o } of records(file, raw)) {
    const from = s.messages.length
    take(s, o)
    for (const m of s.messages.slice(from)) m.turn = m.role === "user" ? ++turn : turn
    if (SELF.test(line)) own.add(turn)
  }
  const kept = s.messages.filter((m) => !own.has(m.turn))
  s.ownRun = s.messages.length - kept.length
  s.messages = kept
  return s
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

function originMatches(dir, repo) {
  const r = run("git", ["-C", dir, "remote", "-v"])
  return r.status === 0 && new RegExp(`github\\.com[:/]${repo.toLowerCase().replace(/[.]/g, "\\.")}(\\.git)?\\s`).test(r.stdout.toLowerCase())
}

// A checkout of the repository, or a pstack-out-of-tree wrapper that holds one as a subfolder.
function holdsCheckout(dir, repo) {
  if (!dir || !existsSync(dir)) return false
  if (originMatches(dir, repo)) return true
  return readdirSync(dir, { withFileTypes: true }).some((e) => e.isDirectory() && !e.name.startsWith(".") && originMatches(join(dir, e.name), repo))
}

const HARNESSES = [
  {
    name: "Claude Code",
    // ~/.claude/projects/<cwd with every non-alphanumeric character as ->/<session id>.jsonl.
    // Subagent transcripts sit one level deeper, in <session id>/subagents/.
    files: (env) => filesUnder(join(env.CLAUDE_CONFIG_DIR || join(homedir(), ".claude"), "projects"), (n) => n.endsWith(".jsonl"), 1),
    take(s, o) {
      if (o.cwd) s.cwd = o.cwd
      if (o.gitBranch) s.branches.add(o.gitBranch)
      if ((o.type !== "user" && o.type !== "assistant") || o.isSidechain || o.isMeta) return
      const content = o.message?.content
      const text = typeof content === "string" ? content : (content ?? []).filter((c) => c.type === "text").map((c) => c.text).join("\n")
      if (text.trim()) s.messages.push({ role: o.type, at: o.timestamp, text })
    },
  },
  {
    name: "Codex",
    // $CODEX_HOME/{sessions/YYYY/MM/DD,archived_sessions}/rollout-*.jsonl, per openai/codex codex-rs/rollout;
    // the line format is in codex-rs/history/src/rollout_payload.rs. Compressed rollouts (.zst) are skipped.
    files: (env) => {
      const home = env.CODEX_HOME || join(homedir(), ".codex")
      const keep = (n) => n.startsWith("rollout-") && n.endsWith(".jsonl")
      return [...filesUnder(join(home, "sessions"), keep, 3), ...filesUnder(join(home, "archived_sessions"), keep, 3)]
    },
    take(s, o) {
      const p = o.payload ?? {}
      if (o.type === "session_meta") {
        s.cwd = p.cwd ?? null
        if (p.git?.branch) s.branches.add(p.git.branch)
      } else if (o.type === "response_item" && p.type === "message" && (p.role === "user" || p.role === "assistant")) {
        const text = (p.content ?? []).filter((c) => c.type === "input_text" || c.type === "output_text").map((c) => c.text).join("\n")
        if (text.trim()) s.messages.push({ role: p.role, at: o.timestamp, text })
      }
    },
  },
]

// The PR URL counts only in what a person or the model wrote. Tool output, such as a gh listing, names many PRs.
function sessionMatch(raw, s, pr, urlToken, branchToken) {
  if (s.messages.some((m) => urlToken.test(m.text))) return "names the PR URL in a message"
  if (!holdsCheckout(s.cwd, pr.repo)) return null
  if (s.branches.has(pr.headRefName)) return `ran on branch ${pr.headRefName} in a checkout of ${pr.repo}`
  if (branchToken && branchToken.test(raw.replace(/"(gitBranch|branch)":"[^"]*"/g, ""))) return `names branch ${pr.headRefName} in a folder that holds ${pr.repo}`
  return null
}

// Keeps the messages within AROUND of one that names the PR, its branch, or a changed file, since the reason
// for a change sits next to where it is discussed. A session with no such message keeps only what the user wrote.
function excerpt(messages, isAnchor) {
  const anchors = messages.flatMap((m, i) => (isAnchor(m.text) ? [i] : []))
  const keep = anchors.length
    ? messages.map((_, i) => anchors.some((a) => Math.abs(a - i) <= AROUND))
    : messages.map((m) => m.role === "user")
  const parts = []
  let gap = 0
  messages.forEach((m, i) => {
    if (!keep[i]) return void gap++
    if (gap) parts.push(`[... ${gap} message(s) left out]\n`)
    gap = 0
    parts.push(`### ${m.role} ${m.at ?? ""}\n\n${clip(m.text)}\n`)
  })
  if (gap) parts.push(`[... ${gap} message(s) left out]\n`)
  return { body: parts.join("\n"), kept: keep.filter(Boolean).length, anchors: anchors.length }
}

const changedPaths = (diff) => [...new Set([...diff.matchAll(/^(?:\+\+\+ b|--- a)\/(.+)$/gm)].map((m) => m[1]))]

function sessions(pr, outDir, paths, env = process.env) {
  const since = Date.parse(pr.commits[0]?.authoredDate ?? pr.createdAt) - 2 * DAY
  const generic = pr.headRefName === pr.baseRefName || ["main", "master", "develop"].includes(pr.headRefName)
  const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const urlToken = new RegExp(`${esc(pr.url)}(?![0-9])`)
  const branchToken = generic ? null : new RegExp(`(^|[^A-Za-z0-9._/-])${esc(pr.headRefName)}($|[^A-Za-z0-9._/-])`)
  const names = [...new Set(paths.flatMap((p) => [p, p.replace(/^.*\//, "")]))]
  const isAnchor = (t) => urlToken.test(t) || (branchToken && branchToken.test(t)) || names.some((n) => t.includes(n))
  const found = []
  let ownRun = 0
  mkdirSync(join(outDir, "sessions"), { recursive: true })
  for (const h of HARNESSES) {
    for (const file of h.files(env)) {
      if (statSync(file).mtimeMs < since) continue
      const raw = readFileSync(file, "utf8")
      if (!raw.includes(pr.headRefName) && !raw.includes(pr.url)) continue
      const s = readSession(file, raw, h.take)
      ownRun += s.ownRun
      const why = sessionMatch(raw, s, pr, urlToken, branchToken)
      if (!why || !s.messages.length) continue
      const name = `${h.name.toLowerCase().replace(/\W+/g, "-")}-${s.id}.md`
      const { body, kept, anchors } = excerpt(s.messages, isAnchor)
      const how = anchors
        ? `${kept} of ${s.messages.length} messages: those within ${AROUND} of the ${anchors} that name the PR, its branch, or a changed file`
        : `${kept} of ${s.messages.length} messages: none names the PR, its branch, or a changed file, so only the user's`
      const text = `# ${h.name} session ${s.id}\n\n- file: ${file}\n- cwd: ${s.cwd}\n- matched: ${why}\n- kept: ${how}${s.ownRun ? `; ${s.ownRun} more from runs of this skill left out` : ""}\n\n${body}`
      writeFileSync(join(outDir, "sessions", name), text)
      found.push({ harness: h.name, file: `sessions/${name}`, matched: why, messages: s.messages.length, kept, bytes: Buffer.byteLength(text) })
    }
  }
  return { found, ownRun }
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
        .map((e) => ({ at: Number.isFinite(e.at) ? new Date(e.at).toISOString() : null, kind: e.kind, text: e.data?.text ?? e.data?.ask?.context }))
        .filter((e) => e.text)
      items.push({ bot: bot.name, title: item.title, status: item.status, description: item.description, doneMeans: item.doneMeans, events })
    }
  }
  return { items }
}

// Diffs one commit at a time, so changes a merge brought in from the base stay out.
function commitDiff(repo, commit) {
  const c = JSON.parse(gh(["api", `repos/${repo}/commits/${commit.oid}`]))
  const head = `# commit ${commit.oid} ${commit.messageHeadline}\n`
  if (c.parents.length > 1) return `${head}# merge commit: its changes come from the branches it merged\n`
  return head + c.files.map((f) => `--- a/${f.previous_filename ?? f.filename}\n+++ b/${f.filename}\n${f.patch ?? "(binary or too large)"}\n`).join("")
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

  const diff = range.from === 0 ? gh(["pr", "diff", String(pr.number), "-R", pr.repo]) : commits.map((c) => commitDiff(pr.repo, c)).join("\n")
  writeFileSync(join(out, "range.diff"), diff)

  const { found, ownRun } = sessions(pr, out, changedPaths(diff))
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
  console.log(`Discussion: ${talk.length} item(s); sessions: ${found.length} (${Math.ceil(found.reduce((n, f) => n + f.bytes, 0) / 1024)} KB, ${ownRun} message(s) from runs of this skill left out); Orca items: ${orca.items ? orca.items.length : `skipped (${orca.skipped})`}`)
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
    if (basename(dirname(resolve(f))) !== "drafts") fail(`${f}: post only files in a drafts/ folder. unexplained.md and other notes are never posted.`)
    const body = readFileSync(f, "utf8").trim()
    const m = (body.split("\n").find((l) => l.trim()) ?? "").trim().match(re)
    if (!m) fail(`${f}: the first line must be a permalink https://github.com/${pr.repo}/blob/<sha>/...`)
    if (m[1] !== pr.headRefOid) fail(`${f}: the permalink names ${m[1].slice(0, 7)}, but the head is now ${pr.headRefOid.slice(0, 7)}. Collect again.`)
    return body
  })
  bodies.forEach((body, i) => {
    const r = run("gh", ["pr", "comment", String(pr.number), "-R", pr.repo, "--body-file", "-"], { input: body })
    if (r.error || r.status) {
      fail(`Posting ${files[i]} failed: ${r.error?.message ?? r.stderr.trim()}\nPosted ${i} of ${files.length}. Post only the rest: ${files.slice(i).join(" ")}`)
    }
    console.log(r.stdout.trim())
  })
}

const strings = (o) => (typeof o === "string" ? [o] : o && typeof o === "object" ? Object.values(o).flatMap(strings) : [])

// Prints every record of a session file that names the text, tool calls and their output included,
// with AROUND_CHARS of its text on each side of each mention.
function around(file, text) {
  if (!file || !text) fail("Usage: supplements.mjs around SESSION.jsonl TEXT")
  let hits = 0
  for (const { n, o } of records(file, readFileSync(file, "utf8"), text)) {
    const body = strings(o).join("\n")
    const kind = [o.type, o.payload?.type, o.message?.content?.[0]?.type].filter((k) => typeof k === "string").join(" ")
    for (let at = body.indexOf(text); at >= 0; at = body.indexOf(text, at + text.length)) {
      hits++
      console.log(`## line ${n} (${kind}) ${o.timestamp ?? ""}\n\n${body.slice(Math.max(0, at - AROUND_CHARS), at + text.length + AROUND_CHARS)}\n`)
    }
  }
  if (!hits) console.log(`${text} does not appear in ${file}`)
}

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { pr: { type: "string" }, repo: { type: "string" }, config: { type: "string" }, out: { type: "string" } },
})
const [command, ...files] = positionals
if (command === "collect") collect(values)
else if (command === "post") post(values, files)
else if (command === "around") around(...files)
else fail("Usage: supplements.mjs collect|post [--pr NUMBER|URL] [--repo OWNER/NAME] [--config FILE] [--out DIR] [FILE...], or around SESSION.jsonl TEXT")
