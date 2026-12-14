#!/usr/bin/env node
// Prints every open PR by one author as a fixed Markdown list. Reads GitHub through gh and never writes to it.
//
//   node pr-summary.mjs [--repo OWNER/NAME]... [--author LOGIN] [--trunk BRANCH]...
//
// --repo defaults to the repository of the current folder. --author defaults to the gh login.
// The trunks are main and each repository's default branch; a --trunk that ends in "/" matches every branch under it.
import { spawnSync } from "node:child_process"
import { parseArgs } from "node:util"

const LIMIT = 100
const BAD = new Set(["FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "STARTUP_FAILURE", "ACTION_REQUIRED"])
const FIELDS = "number,title,url,isDraft,mergeable,baseRefName,headRefName,isCrossRepository,reviewRequests,latestReviews,statusCheckRollup"
const THREADS = `query($q:String!,$after:String){search(query:$q,type:ISSUE,first:50,after:$after){
pageInfo{hasNextPage endCursor} nodes{... on PullRequest{number
reviewThreads(first:100){totalCount nodes{isResolved}}}}}}`
const GROUPS = ["対応が必要", "レビュー待ち", "承認済み（マージ待ち）", "Draft: 積み上げ（下から順）", "Draft: 単独"]

function fail(message) {
  console.error(message)
  process.exit(1)
}

function gh(...args) {
  const r = spawnSync("gh", args, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 })
  if (r.error) fail(`gh を起動できません: ${r.error.message}`)
  if (r.status) fail(`gh が失敗しました: ${r.stderr.trim()}`)
  return JSON.parse(r.stdout)
}

function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms)
}

function fetchPrs(repo, author) {
  let prs
  for (let attempt = 0; attempt < 3; attempt++) {
    prs = gh("pr", "list", "-R", repo, "--author", author, "--state", "open", "--limit", String(LIMIT), "--json", FIELDS)
    if (attempt === 2 || prs.every((p) => p.mergeable !== "UNKNOWN")) break
    sleep(5000)
  }
  if (prs.length >= LIMIT) fail(`${repo} に PR が ${LIMIT} 本以上あり、全部取れていない可能性があります`)
  return prs
}

function unresolvedThreads(repo, author) {
  const out = new Map()
  let after
  for (;;) {
    const args = ["api", "graphql", "-f", `query=${THREADS}`, "-f", `q=repo:${repo} is:pr is:open author:${author}`]
    if (after) args.push("-f", `after=${after}`)
    const page = gh(...args).data.search
    for (const n of page.nodes) {
      const t = n.reviewThreads
      out.set(n.number, [t.nodes.filter((x) => !x.isResolved).length, t.totalCount > 100])
    }
    if (!page.pageInfo.hasNextPage) return out
    after = page.pageInfo.endCursor
  }
}

// Looks only at the newest non-skipped run of each check name.
function checks(pr) {
  const latest = new Map()
  for (const c of pr.statusCheckRollup ?? []) {
    const result = c.conclusion || c.state || c.status || ""
    if (result === "SKIPPED" || result === "NEUTRAL") continue
    const name = c.name || c.context
    const key = `${c.workflowName ?? ""}\0${name}`
    const at = c.startedAt ?? ""
    if (!latest.has(key) || at >= latest.get(key).at) latest.set(key, { name, at, result })
  }
  const runs = [...latest.values()]
  const failed = runs.filter((r) => BAD.has(r.result)).map((r) => r.name).sort()
  const running = runs.filter((r) => !BAD.has(r.result) && r.result !== "SUCCESS").map((r) => r.name).sort()
  return { failed, running, any: runs.length > 0 }
}

const label = (pr) => `${pr.isDraft ? "[Draft] " : ""}${pr.title} (#${pr.number})`
const code = (names) => names.map((n) => `\`${n}\``).join("、")

function describe(pr, parent, threads, author) {
  const problems = []
  const notes = []
  const { failed, running, any } = checks(pr)
  if (pr.mergeable === "CONFLICTING") problems.push("衝突あり")
  if (failed.length) problems.push(`CI が失敗（${code(failed)}）`)
  const reviews = new Map()
  for (const r of pr.latestReviews) if (r.author && r.author.login !== author) reviews.set(r.author.login, r.state)
  const requested = pr.reviewRequests.map((r) => r.login || r.name || r.slug)
  const by = (state, skipRequested) =>
    [...reviews].filter(([a, s]) => s === state && !(skipRequested && requested.includes(a))).map(([a]) => a)
  const changes = by("CHANGES_REQUESTED", true)
  if (changes.length) problems.push(`${changes.join("、")} から修正の依頼あり`)
  const [count, more] = threads.get(pr.number) ?? [0, false]
  if (count) problems.push(`未解決のレビュースレッドが${count}件${more ? "以上" : ""}`)
  const approved = by("APPROVED", true)
  const commented = by("COMMENTED", false)
  notes.push(parent ? `「${label(parent)}」の上` : `${pr.baseRefName} 向け`)
  if (approved.length) notes.push(`${approved.join("、")} が承認済み`)
  if (commented.length) notes.push(`${commented.join("、")} がコメント済み`)
  if (requested.length) notes.push(`${requested.join("、")} にレビュー依頼中`)
  else if (!pr.isDraft && !reviews.size) notes.push("レビュー依頼がまだ")
  if (pr.mergeable === "UNKNOWN") notes.push("衝突の有無は GitHub が確認中")
  if (running.length) notes.push(`CI は実行中（${code(running)}）`)
  else if (!any) notes.push("CI の結果なし")
  return { problem: problems.length > 0, approved: approved.length > 0, text: [...problems, ...notes].join("。") }
}

// Returns the group headings and lines for one repository, with each stack listed bottom first.
function render(prs, threads, author, isTrunk) {
  const byNumber = (a, b) => a.number - b.number
  // A PR from a fork has its head branch in another repository, so no PR here can sit on it.
  const byHead = new Map(prs.filter((p) => !p.isCrossRepository).map((p) => [p.headRefName, p]))
  const parent = new Map(prs.map((p) => [p.number, byHead.get(p.baseRefName)]))
  const children = new Map()
  for (const p of [...prs].sort(byNumber)) {
    const up = parent.get(p.number)
    if (up) children.set(up.number, [...(children.get(up.number) ?? []), p])
  }
  const order = []
  const seen = new Set()
  const walk = (p) => {
    if (seen.has(p.number)) return
    seen.add(p.number)
    order.push(p)
    for (const c of children.get(p.number) ?? []) walk(c)
  }
  for (const p of [...prs].sort(byNumber)) if (!parent.get(p.number)) walk(p)
  for (const p of prs) walk(p)

  const groups = new Map(GROUPS.map((g) => [g, []]))
  for (const p of order) {
    const up = parent.get(p.number)
    const { problem, approved, text: summary } = describe(p, up, threads, author)
    let text = summary
    let group
    if (problem) group = GROUPS[0]
    else if (!p.isDraft) group = approved ? GROUPS[2] : GROUPS[1]
    else group = up || children.has(p.number) ? GROUPS[3] : GROUPS[4]
    if (!up && !isTrunk(p.baseRefName)) text += "。base のブランチの PR は open の中にない"
    groups.get(group).push(`- [${label(p)}](${p.url})\n  - ${text}`)
  }
  const listed = [...groups.values()].reduce((n, g) => n + g.length, 0)
  if (listed !== prs.length) fail("一覧から漏れた PR があります")
  return [...groups].filter(([, lines]) => lines.length)
}

function main() {
  const { values } = parseArgs({
    options: {
      repo: { type: "string", multiple: true },
      author: { type: "string" },
      trunk: { type: "string", multiple: true },
    },
  })
  const login = values.author?.replace(/^@/, "")
  const author = !login || login === "me" ? gh("api", "user").login : login
  const repos = (values.repo ? [...new Set(values.repo)] : [undefined]).map((r) =>
    gh("repo", "view", ...(r ? [r] : []), "--json", "nameWithOwner,defaultBranchRef"),
  )
  const sections = repos.map((r) => {
    const repo = r.nameWithOwner
    const trunks = ["main", r.defaultBranchRef?.name, ...(values.trunk ?? [])].filter(Boolean)
    const isTrunk = (branch) => trunks.some((t) => (t.endsWith("/") ? branch.startsWith(t) : branch === t))
    const prs = fetchPrs(repo, author)
    return { repo, count: prs.length, groups: render(prs, unresolvedThreads(repo, author), author, isTrunk) }
  })
  const total = sections.reduce((n, s) => n + s.count, 0)
  const out = [`open の PR: ${total}本（${sections.map((s) => (sections.length > 1 ? `${s.repo} ${s.count}本` : s.repo)).join("、")}）`]
  const depth = sections.length > 1 ? "###" : "##"
  for (const s of sections) {
    if (sections.length > 1 && s.count) out.push(`\n## ${s.repo}`)
    for (const [name, lines] of s.groups) out.push(`\n${depth} ${name}（${lines.length}本）\n${lines.join("\n")}`)
  }
  console.log(out.join("\n"))
}

main()
