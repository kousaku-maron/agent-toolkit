#!/usr/bin/env node
// Reads an X (Twitter) post, its thread, its replies, or the X Article it carries, through public mirror APIs,
// with no login and no API key, and prints it as Markdown.
//
//   node x-read.mjs <post URL or id> [--replies]
//
// It tries fxtwitter, then vxtwitter, then the syndication API, and uses the first one that returns the post.
// X_READ_FXTWITTER_URL, X_READ_VXTWITTER_URL, and X_READ_SYNDICATION_URL send the requests to other servers.
// It never downloads media; it prints the media URLs.
import { parseArgs } from "node:util"

const TIMEOUT_MS = 20000
const USAGE = "Usage: node x-read.mjs <post URL, such as https://x.com/<user>/status/<id>, or the id> [--replies]"

function fail(message, code = 1) {
  console.error(message)
  process.exit(code)
}

// Post: { type: "post", url, id, author: { name, handle }, createdAt, counts, text, article, media, quote }
//   counts holds only the numbers the mirror gave: likes, reposts, replies, quotes, views, bookmarks.
//   article: { title, markdown, complete } or null. media: [{ kind: "image" | "video" | "gif", url }].
//   quote: a Post with quote null, a Tombstone, or null.
// Tombstone: { type: "tombstone", reason, message }, a post the mirror says is unavailable.
// Result: { mirror, post, thread: the same author's posts after the requested one, replies: Post[] or null, gaps }

const MIRRORS = [
  {
    name: "fxtwitter",
    envVar: "X_READ_FXTWITTER_URL",
    defaultBase: "https://api.fxtwitter.com",
    url: (base, target, wantReplies) => `${base}/2/${wantReplies ? "conversation" : "thread"}/${target.id}`,
    parse: parseFx,
  },
  {
    name: "vxtwitter",
    envVar: "X_READ_VXTWITTER_URL",
    defaultBase: "https://api.vxtwitter.com",
    url: (base, target) => `${base}/${target.handle || "i"}/status/${target.id}`,
    parse: (json, wantReplies) => flatResult("vxtwitter", vxPost(json, true), wantReplies),
  },
  {
    name: "syndication",
    envVar: "X_READ_SYNDICATION_URL",
    defaultBase: "https://cdn.syndication.twimg.com",
    url: (base, target) => `${base}/tweet-result?id=${target.id}&lang=en&token=${syndicationToken(target.id)}`,
    parse: (json, wantReplies) => flatResult("syndication", syndPost(json, true), wantReplies),
  },
]

function syndicationToken(id) {
  return ((Number(id) / 1e15) * Math.PI).toString(36).replace(/(0+|\.)/g, "")
}

function readTarget(argv) {
  let parsed
  try {
    parsed = parseArgs({ args: argv, allowPositionals: true, options: { replies: { type: "boolean", default: false } } })
  } catch (e) {
    fail(`${e.message}\n${USAGE}`, 2)
  }
  const { values, positionals } = parsed
  if (positionals.length !== 1) fail(USAGE, 2)
  return { ...parsePostRef(positionals[0].trim()), wantReplies: values.replies }
}

// { id, handle } from a post URL on x.com or twitter.com, or from a bare id. handle is null when the URL has none.
function parsePostRef(arg) {
  if (/^\d+$/.test(arg)) return { id: arg, handle: null }
  let url
  try {
    url = new URL(/^https?:\/\//i.test(arg) ? arg : `https://${arg}`)
  } catch {
    fail(`${arg} is not a URL.\n${USAGE}`, 2)
  }
  const host = url.hostname.toLowerCase().replace(/^(www|mobile)\./, "")
  if (host !== "x.com" && host !== "twitter.com") fail(`${arg} is not an x.com or twitter.com URL.\n${USAGE}`, 2)
  const parts = url.pathname.split("/").filter(Boolean)
  if (parts[0] === "i" && parts[1] === "article") {
    fail(
      `${arg} names an article, not a post, and no mirror can read an article by its id.\n` +
        "Paste the URL of the post that published the article instead: x.com/<user>/status/<id>.",
      2,
    )
  }
  const at = parts.findIndex((p) => p === "status" || p === "statuses")
  if (at < 1 || !/^\d+$/.test(parts[at + 1] || "")) fail(`${arg} is not the URL of a post.\n${USAGE}`, 2)
  return { id: parts[at + 1], handle: at === 1 && parts[0] !== "i" ? parts[0] : null }
}

async function getJson(url) {
  let res, text
  try {
    res = await fetch(url, { signal: AbortSignal.timeout(TIMEOUT_MS), headers: { accept: "application/json" } })
    text = await res.text()
  } catch (e) {
    throw new Error(e.name === "TimeoutError" ? `no answer in ${TIMEOUT_MS / 1000} s` : e.cause?.message || e.message)
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  try {
    return JSON.parse(text)
  } catch {
    throw new Error(`HTTP ${res.status}, but the answer is not JSON`)
  }
}

function counts(fields) {
  return Object.fromEntries(Object.entries(fields).filter(([, n]) => typeof n === "number"))
}

function isoFromEpoch(seconds, fallback) {
  return typeof seconds === "number" ? new Date(seconds * 1000).toISOString() : fallback || ""
}

// The highest-bitrate MP4 among Twitter video variants.
function bestVariant(variants) {
  const mp4 = (variants || []).filter((v) => v.content_type === "video/mp4" && v.url)
  mp4.sort((a, b) => (b.bitrate || 0) - (a.bitrate || 0))
  return mp4[0]?.url || (variants || [])[0]?.url || ""
}

// fxtwitter v2

function parseFx(json, wantReplies) {
  const post = fxPost(json?.status, true)
  if (post.type !== "post") throw new Error(`no post in the answer${json?.message ? ` (${json.message})` : ""}`)
  const chain = (json.thread || []).map((s) => fxPost(s, true))
  const at = chain.findIndex((p) => p.id === post.id)
  const handle = post.author.handle.toLowerCase()
  const thread = at < 0 ? [] : chain.slice(at + 1).filter((p) => p.type === "tombstone" || p.author.handle.toLowerCase() === handle)
  const gaps = []
  let replies = null
  if (wantReplies) {
    const shown = new Set(chain.map((p) => p.id))
    replies = (json.replies || []).map((s) => fxPost(s, true)).filter((p) => !shown.has(p.id))
    if (json.cursor?.bottom) gaps.push("only the first page of replies is shown")
  }
  return { post, thread, replies, gaps }
}

function fxPost(s, withQuote) {
  if (!s || s.type === "tombstone") return { type: "tombstone", reason: s?.reason || "unavailable", message: s?.message || "" }
  return {
    type: "post",
    url: s.url || "",
    id: String(s.id),
    author: { name: s.author?.name || "", handle: s.author?.screen_name || "" },
    createdAt: isoFromEpoch(s.created_timestamp, s.created_at),
    counts: counts({ likes: s.likes, reposts: s.reposts, replies: s.replies, quotes: s.quotes, views: s.views, bookmarks: s.bookmarks }),
    text: s.text || "",
    article: s.article ? fxArticle(s.article) : null,
    media: (s.media?.all || [...(s.media?.photos || []), ...(s.media?.videos || [])])
      .filter((m) => m.url && m.type !== "mosaic_photo")
      .map((m) => ({ kind: m.type === "photo" ? "image" : m.type, url: m.url })),
    quote: withQuote && s.quote ? fxPost(s.quote, false) : null,
  }
}

// Media of an article's media_entities entry: { kind, url }.
function articleMedia(info) {
  if (!info) return null
  if (info.original_img_url) return { kind: "image", url: info.original_img_url }
  const url = bestVariant(info.video_info?.variants)
  return url ? { kind: info.type === "animated_gif" ? "gif" : "video", url } : null
}

const BLOCK_PREFIX = {
  "header-one": "### ",
  "header-two": "#### ",
  "header-three": "##### ",
  "unordered-list-item": "- ",
  blockquote: "> ",
}

// The article body as Markdown, from its Draft.js blocks. Headings start at ###, below the "## Article" heading.
function fxArticle(a) {
  const entities = new Map((a.content?.entityMap || []).map((e) => [String(e.key), e.value]))
  const media = new Map((a.media_entities || []).map((m) => [String(m.media_id), articleMedia(m.media_info)]))
  const parts = []
  const cover = a.cover_media?.media_info?.original_img_url
  if (cover) parts.push({ text: `![cover](${cover})` })
  let number = 0
  for (const block of a.content?.blocks || []) {
    number = block.type === "ordered-list-item" ? number + 1 : 0
    if (block.type === "atomic") {
      const entity = entities.get(String(block.entityRanges?.[0]?.key))
      if (entity) parts.push({ text: atomicMarkdown(entity, media) })
      continue
    }
    if (!block.text.trim()) continue
    const prefix = block.type === "ordered-list-item" ? `${number}. ` : BLOCK_PREFIX[block.type] || ""
    parts.push({ text: prefix + block.text.replace(/\n/g, prefix === "> " ? "\n> " : "\n"), list: block.type.endsWith("list-item") ? block.type : "" })
  }
  // Items of one list sit on consecutive lines; every other block is its own paragraph.
  const markdown = parts.map((p, i) => (i === 0 ? "" : p.list && p.list === parts[i - 1].list ? "\n" : "\n\n") + p.text).join("")
  return { title: (a.title || "").trim(), markdown, complete: true }
}

function atomicMarkdown(entity, media) {
  const data = entity.data || {}
  if (entity.type === "TWEET") return `[Embedded post](https://x.com/i/status/${data.tweetId})`
  if (entity.type === "MARKDOWN") return data.markdown || ""
  if (entity.type === "MEDIA") {
    return (data.mediaItems || [])
      .map((item) => media.get(String(item.mediaId)))
      .map((m) => (!m ? "(media not available)" : m.kind === "image" ? `![image](${m.url})` : `[${m.kind}](${m.url})`))
      .join("\n\n")
  }
  return ""
}

// vxtwitter and syndication: one post, no thread, no replies.

function flatResult(mirror, post, wantReplies) {
  const gaps = [wantReplies ? `thread and replies are not available from ${mirror}` : `the thread is not available from ${mirror}`]
  if (post.article && !post.article.complete) gaps.push(`only the article preview is available from ${mirror}`)
  return { post, thread: [], replies: null, gaps }
}

function vxPost(j, withQuote) {
  if (!j?.tweetID) throw new Error("no post in the answer")
  const handle = j.user_screen_name || ""
  const previewLines = (j.article?.preview_text || "").split("\n").map((l) => l.trim())
  const preview = [j.article?.image ? `![cover](${j.article.image})` : "", ...previewLines].filter(Boolean).join("\n\n")
  return {
    type: "post",
    url: handle ? `https://x.com/${handle}/status/${j.tweetID}` : j.tweetURL || "",
    id: String(j.tweetID),
    author: { name: j.user_name || "", handle },
    createdAt: isoFromEpoch(j.date_epoch, j.date),
    counts: counts({ likes: j.likes, reposts: j.retweets, replies: j.replies }),
    text: j.text || "",
    article: j.article ? { title: (j.article.title || "").trim(), markdown: preview, complete: false } : null,
    media: (j.media_extended || []).filter((m) => m.url).map((m) => ({ kind: m.type === "image" ? "image" : m.type, url: m.url })),
    quote: withQuote && j.qrt ? vxPost(j.qrt, false) : null,
  }
}

function syndPost(j, withQuote) {
  if (j?.__typename !== "Tweet" || !j.id_str) throw new Error(`no post in the answer${j?.__typename ? ` (${j.__typename})` : ""}`)
  const handle = j.user?.screen_name || ""
  return {
    type: "post",
    url: `https://x.com/${handle || "i"}/status/${j.id_str}`,
    id: j.id_str,
    author: { name: j.user?.name || "", handle },
    createdAt: j.created_at || "",
    counts: counts({ likes: j.favorite_count, replies: j.conversation_count }),
    text: j.text || "",
    article: null,
    media: (j.mediaDetails || [])
      .map((m) =>
        m.type === "photo"
          ? { kind: "image", url: m.media_url_https }
          : { kind: m.type === "animated_gif" ? "gif" : "video", url: bestVariant(m.video_info?.variants) },
      )
      .filter((m) => m.url),
    quote: withQuote && j.quoted_tweet ? syndPost(j.quoted_tweet, false) : null,
  }
}

// Markdown

const COUNT_LABELS = [
  ["likes", "Likes"],
  ["reposts", "Reposts"],
  ["replies", "Replies"],
  ["quotes", "Quotes"],
  ["bookmarks", "Bookmarks"],
  ["views", "Views"],
]

function byline(post) {
  return `${post.author.name || post.author.handle} (@${post.author.handle})`
}

function countsLine(c) {
  return COUNT_LABELS.filter(([key]) => key in c)
    .map(([key, label]) => `${label} ${c[key].toLocaleString("en-US")}`)
    .join(" · ")
}

function tombstoneLine(t) {
  return `_Unavailable post (${t.reason})${t.message ? `: ${t.message}` : ""}_`
}

function mediaLines(media) {
  return media.map((m) => `- ${m.kind}: ${m.url}`).join("\n")
}

// Text, article, media, and quote of a post. A post below the top one shows its article as a bold title line.
function body(post, top) {
  const out = []
  if (post.text) out.push(post.text)
  if (post.article) {
    out.push(top ? `## Article: ${post.article.title}` : `**Article: ${post.article.title}**`)
    if (post.article.markdown) out.push(post.article.markdown)
  }
  if (post.media.length) out.push(`Media:\n${mediaLines(post.media)}`)
  if (post.quote) out.push(quoteBlock(post.quote))
  return out
}

function quoteBlock(q) {
  const lines = q.type === "tombstone" ? [`Quoting: ${tombstoneLine(q)}`] : [`Quoting ${byline(q)}, ${q.url}`, ...body(q, false)]
  return lines
    .join("\n\n")
    .split("\n")
    .map((l) => (l ? `> ${l}` : ">"))
    .join("\n")
}

function child(post, heading) {
  if (post.type === "tombstone") return [`### ${heading}`, tombstoneLine(post)]
  const meta = [post.url, post.createdAt, countsLine(post.counts)].filter(Boolean).join(" · ")
  return [`### ${heading}: ${byline(post)}`, meta, ...body(post, false)]
}

function render({ mirror, post, thread, replies, gaps }) {
  const meta = [`- URL: ${post.url}`]
  if (post.createdAt) meta.push(`- Posted: ${post.createdAt}`)
  if (Object.keys(post.counts).length) meta.push(`- ${countsLine(post.counts)}`)
  meta.push(`- Read through: ${mirror}`)
  const out = [`# ${byline(post)}`, meta.join("\n"), ...body(post, true)]
  if (thread.length) {
    out.push("## Thread")
    thread.forEach((p, i) => out.push(...child(p, `${i + 2}`)))
  }
  if (replies) {
    out.push("## Replies")
    if (!replies.length) out.push("No replies were returned.")
    replies.forEach((p, i) => out.push(...child(p, `Reply ${i + 1}`)))
  }
  if (gaps.length) out.push(`## Notes\n\n${gaps.map((g) => `- ${g[0].toUpperCase()}${g.slice(1)}.`).join("\n")}`)
  return out.join("\n\n")
}

const target = readTarget(process.argv.slice(2))
const reasons = []
let markdown = null
for (const mirror of MIRRORS) {
  const base = (process.env[mirror.envVar] || mirror.defaultBase).replace(/\/+$/, "")
  try {
    const result = mirror.parse(await getJson(mirror.url(base, target, target.wantReplies)), target.wantReplies)
    markdown = render({ mirror: mirror.name, ...result })
    break
  } catch (e) {
    reasons.push(`${mirror.name}: ${e.message}`)
  }
}
// Set exitCode instead of calling process.exit, which can cut off a long answer written to a pipe.
if (markdown !== null) {
  console.log(markdown)
} else {
  console.error(`Could not read post ${target.id} through any mirror:\n${reasons.map((r) => `- ${r}`).join("\n")}`)
  process.exitCode = 1
}
