#!/usr/bin/env bash
set -euo pipefail

# Tests plugins/mstack/skills/x-read against a fake server on 127.0.0.1 that
# stands in for all three mirrors: which mirror it falls back to and says it
# used, the article body built from its blocks, the thread and the quote it
# shows, when it reads replies, what it prints when every mirror fails, and the
# inputs it refuses before any request. It never calls the real network.
#
#   ./plugins/mstack/tests/test-x-read.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
PLUGIN="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SCRIPT="$PLUGIN/skills/x-read/scripts/x-read.mjs"
SANDBOX="$(mktemp -d)"
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then kill "$SERVER_PID" 2>/dev/null || true; fi
  rm -rf "$SANDBOX"
}
trap cleanup EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
FAILURES=0

check() {
  # check <description> <command...>
  local name="$1"
  shift
  if "$@"; then
    echo "ok   - $name"
  else
    echo "FAIL - $name"
    FAILURES=$((FAILURES + 1))
  fi
}

# The fake server logs each request path as one line. The fxtwitter mirror
# lives under /fx, vxtwitter under /vx, and syndication under /synd; each
# answers the fixture for the post id in the path, or a 404. All accounts and
# ids are made up.
LOG="$SANDBOX/requests.log"
cat >"$SANDBOX/server.mjs" <<'EOF'
import { appendFileSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
const [portFile, log] = process.argv.slice(2)

const ada = { name: "Ada Example", screen_name: "ada_example", id: "11" }
const ben = { name: "Ben Sample", screen_name: "ben_sample", id: "22" }
const cy = { name: "Cy Fiction", screen_name: "cy_fiction", id: "33" }
const fx = (id, author, text, extra = {}) => ({
  type: "status", id, url: `https://x.com/${author.screen_name}/status/${id}`, text, author,
  likes: 10, reposts: 2, replies: 3, quotes: 1, bookmarks: 4, views: null,
  created_at: "Mon Mar 23 14:08:00 +0000 2026", created_timestamp: 1774274880, media: {}, ...extra,
})

const main = fx("1001", ada, "Main post text", {
  media: { all: [{ type: "photo", url: "https://pbs.twimg.com/media/fake-photo.jpg" }] },
  quote: fx("900", ben, "Quoted post text", { quote: fx("800", cy, "Quote of quote text") }),
})
const chain = [
  fx("999", ada, "Earlier post in chain"),
  main,
  fx("1002", ada, "Second post in chain"),
  fx("1003", ben, "Other author in chain"),
  { type: "tombstone", reason: "deleted", message: "This post was deleted" },
  fx("1004", ada, "Third post in chain"),
]

const article = {
  title: "Fictional field notes",
  preview_text: "Preview only",
  cover_media: { media_id: "500", media_info: { original_img_url: "https://pbs.twimg.com/media/fake-cover.jpg" } },
  content: {
    blocks: [
      { type: "header-one", text: "Opening heading", entityRanges: [] },
      { type: "unstyled", text: "First paragraph of the article.", entityRanges: [] },
      { type: "unordered-list-item", text: "Bullet one", entityRanges: [] },
      { type: "unordered-list-item", text: "Bullet two", entityRanges: [] },
      { type: "ordered-list-item", text: "Step one", entityRanges: [] },
      { type: "ordered-list-item", text: "Step two", entityRanges: [] },
      { type: "blockquote", text: "A quoted line", entityRanges: [] },
      { type: "header-two", text: "Embedded things", entityRanges: [] },
      { type: "atomic", text: " ", entityRanges: [{ key: 0, length: 1, offset: 0 }] },
      { type: "atomic", text: " ", entityRanges: [{ key: 1, length: 1, offset: 0 }] },
      { type: "atomic", text: " ", entityRanges: [{ key: 2, length: 1, offset: 0 }] },
    ],
    entityMap: [
      { key: "1", value: { type: "MEDIA", data: { mediaItems: [{ mediaId: "601" }, { mediaId: "602" }] } } },
      { key: "0", value: { type: "TWEET", data: { tweetId: "7777" } } },
      { key: "2", value: { type: "MARKDOWN", data: { markdown: "```sh\necho fictional\n```" } } },
    ],
  },
  media_entities: [
    { media_id: "601", media_info: { original_img_url: "https://pbs.twimg.com/media/fake-inline.jpg" } },
    { media_id: "602", media_info: { video_info: { variants: [
      { content_type: "video/mp4", bitrate: 100, url: "https://video.twimg.com/fake-low.mp4" },
      { content_type: "video/mp4", bitrate: 900, url: "https://video.twimg.com/fake-high.mp4" },
    ] } } },
  ],
}
const articlePost = fx("2001", ada, "", { article })

const vx = (id, extra = {}) => ({
  tweetID: id, tweetURL: `https://twitter.com/ben_sample/status/${id}`, text: `Vx post ${id}`,
  user_name: "Ben Sample", user_screen_name: "ben_sample", date: "Fri Jan 02 20:16:39 +0000 2026",
  date_epoch: 1767384999, likes: 5, retweets: 1, replies: 0, media_extended: [], qrt: null, ...extra,
})
const html = { status: 200, type: "text/html", body: "<html><body>Something went wrong</body></html>" }
const json = (value, status = 200) => ({ status, type: "application/json", body: JSON.stringify(value) })

const routes = {
  "fx-thread-1001": json({ code: 200, status: main, thread: chain }),
  "fx-conversation-1001": json({
    code: 200, status: main, thread: chain, cursor: { bottom: "next" },
    replies: [fx("1101", cy, "First reply text"), fx("1002", ada, "Second post in chain")],
  }),
  "fx-thread-2001": json({ code: 200, status: articlePost, thread: [articlePost] }),
  "fx-thread-3001": json({ code: 500, message: "boom" }, 500),
  "vx-3001": json(vx("3001", { qrt: vx("3002", { qrt: vx("3003") }) })),
  "fx-thread-4001": json({ code: 404, message: "NOT_FOUND", status: null }),
  "vx-4001": html,
  "synd-4001": json({
    __typename: "Tweet", id_str: "4001", text: "Syndication post text", created_at: "2026-01-02T20:16:39.000Z",
    favorite_count: 7, conversation_count: 2, user: { name: "Cy Fiction", screen_name: "cy_fiction" },
    mediaDetails: [{ type: "video", media_url_https: "https://pbs.twimg.com/fake-thumb.jpg", video_info: { variants: [
      { content_type: "application/x-mpegURL", url: "https://video.twimg.com/fake.m3u8" },
      { content_type: "video/mp4", bitrate: 300, url: "https://video.twimg.com/fake-synd.mp4" },
    ] } }],
  }),
  "fx-thread-5001": json({ code: 404, message: "NOT_FOUND" }),
  "vx-5001": json({ error: "Failed to scan your link" }),
  "synd-5001": json({ error: "forbidden" }, 403),
  "fx-thread-6001": json({ code: 500 }, 500),
  "vx-6001": json(vx("6001", { text: "http://x.com/i/article/123", article: { title: "Vx article", preview_text: "Vx preview text", image: "https://pbs.twimg.com/media/fake-vx-cover.jpg" } })),
}

function key(path) {
  let m = /^\/fx\/2\/(thread|conversation)\/(\d+)$/.exec(path)
  if (m) return `fx-${m[1]}-${m[2]}`
  m = /^\/vx\/[^/]+\/status\/(\d+)$/.exec(path)
  if (m) return `vx-${m[1]}`
  m = /^\/synd\/tweet-result\?id=(\d+)&/.exec(path)
  if (m) return `synd-${m[1]}`
  return ""
}

const server = createServer((req, res) => {
  appendFileSync(log, `${req.url}\n`)
  const route = routes[key(req.url)] || json({ code: 404, message: "NOT_FOUND" }, 404)
  res.writeHead(route.status, { "content-type": route.type })
  res.end(route.body)
})
server.listen(0, "127.0.0.1", () => writeFileSync(portFile, String(server.address().port)))
EOF
: >"$LOG"
node "$SANDBOX/server.mjs" "$SANDBOX/port" "$LOG" &
SERVER_PID=$!
tries=0
while [[ ! -s "$SANDBOX/port" ]]; do
  tries=$((tries + 1))
  if [[ "$tries" -gt 100 ]]; then
    echo "test-x-read: the fake server did not start." >&2
    exit 1
  fi
  sleep 0.1
done
PORT="$(cat "$SANDBOX/port")"
export X_READ_FXTWITTER_URL="http://127.0.0.1:$PORT/fx"
export X_READ_VXTWITTER_URL="http://127.0.0.1:$PORT/vx"
export X_READ_SYNDICATION_URL="http://127.0.0.1:$PORT/synd/"

# run [script argument]...: clears the request log, runs the script, sets $RC,
# and writes the output to $OUT and $ERR.
OUT="$SANDBOX/out" ERR="$SANDBOX/err"
run() {
  : >"$LOG"
  node "$SCRIPT" "$@" >"$OUT" 2>"$ERR" && RC=0 || RC=$?
}

requests() { wc -l <"$LOG" | tr -d ' '; }
has() { grep -qF -- "$1" "$OUT"; }
lacks() { ! grep -qF -- "$1" "$OUT"; }
line() { grep -qxF -- "$1" "$OUT"; }
err_has() { grep -qF -- "$1" "$ERR"; }
requested() { test "$(cat "$LOG")" = "$1"; }
# next_line <first> <second>: a line equal to the first is followed by a line equal to the second.
next_line() { grep -A1 -xF -- "$1" "$OUT" | grep -qxF -- "$2"; }
# before <first> <second>: both appear in the output, the first one earlier.
before() {
  local a b
  a="$(grep -nF -- "$1" "$OUT" | head -n 1 | cut -d: -f1)"
  b="$(grep -nF -- "$2" "$OUT" | head -n 1 | cut -d: -f1)"
  [[ -n "$a" && -n "$b" && "$a" -lt "$b" ]]
}

echo "# a post with a thread and a quote, through fxtwitter"
run https://x.com/ada_example/status/1001
check "it succeeds" test "$RC" -eq 0
check "it is one request, to the thread endpoint" requested "/fx/2/thread/1001"
check "the heading names the author and handle" line "# Ada Example (@ada_example)"
check "it says which mirror it read through" line "- Read through: fxtwitter"
check "it prints the post URL" line "- URL: https://x.com/ada_example/status/1001"
check "it prints the time from the timestamp" has "2026-03-23T14:08:00.000Z"
check "it prints the counts it got" has "Likes 10 · Reposts 2 · Replies 3 · Quotes 1 · Bookmarks 4"
check "it skips the views the mirror did not give" lacks "Views"
check "it prints the text" has "Main post text"
check "it lists the media URL" has "- image: https://pbs.twimg.com/media/fake-photo.jpg"
check "it shows the quoted post as a blockquote" has "> Quoted post text"
check "the quote names its author and URL" has "> Quoting Ben Sample (@ben_sample), https://x.com/ben_sample/status/900"
check "it drops the quote of the quote" lacks "Quote of quote text"
check "the thread has the later posts by the same author, in order" before "Second post in chain" "Third post in chain"
check "the thread comes after the post" before "Main post text" "## Thread"
check "the thread leaves out posts before the requested one" lacks "Earlier post in chain"
check "the thread leaves out other authors" lacks "Other author in chain"
check "the thread marks a deleted post" has "This post was deleted"
check "without --replies there is no replies section" lacks "## Replies"
check "without --replies no reply text appears" lacks "First reply text"

echo "# --replies"
run https://x.com/ada_example/status/1001 --replies
check "--replies succeeds" test "$RC" -eq 0
check "--replies is one request, to the conversation endpoint" requested "/fx/2/conversation/1001"
check "it shows the replies section" line "## Replies"
check "it shows the reply text" has "First reply text"
check "it does not repeat a thread post as a reply" test "$(grep -cF "Second post in chain" "$OUT")" -eq 1
check "it says only the first page of replies is shown" has "Only the first page of replies is shown"

echo "# URL forms"
run "https://mobile.twitter.com/ada_example/status/1001/photo/1?s=20"
check "a mobile.twitter.com URL with a trailing path and query works" requested "/fx/2/thread/1001"
run www.x.com/ada_example/status/1001
check "a www.x.com URL without a scheme works" test "$RC" -eq 0
run 1001
check "a bare id works" requested "/fx/2/thread/1001"

echo "# an X Article, through fxtwitter"
run https://x.com/ada_example/status/2001
check "it succeeds" test "$RC" -eq 0
check "the article gets its own heading" line "## Article: Fictional field notes"
check "it shows the cover image" has "![cover](https://pbs.twimg.com/media/fake-cover.jpg)"
check "a header-one block sits below the article heading" line "### Opening heading"
check "a header-two block is one level lower" line "#### Embedded things"
check "a paragraph is printed" line "First paragraph of the article."
check "bullet two follows bullet one on the next line" next_line "- Bullet one" "- Bullet two"
check "ordered items are numbered" next_line "1. Step one" "2. Step two"
check "a blockquote block is quoted" line "> A quoted line"
check "an embedded post becomes a link" has "https://x.com/i/status/7777"
check "an embedded image becomes an image line" has "![image](https://pbs.twimg.com/media/fake-inline.jpg)"
check "an embedded video links its best MP4" has "[video](https://video.twimg.com/fake-high.mp4)"
check "it leaves out the other variants" lacks "fake-low.mp4"
check "a MARKDOWN entity is printed verbatim" has "echo fictional"
check "blocks keep their order" before "Opening heading" "echo fictional"
check "the full article needs no preview note" lacks "preview"

echo "# fxtwitter fails with HTTP 500, vxtwitter answers"
run https://x.com/ben_sample/status/3001
check "it succeeds" test "$RC" -eq 0
check "it tried fxtwitter, then vxtwitter with the handle" requested "/fx/2/thread/3001
/vx/ben_sample/status/3001"
check "it says it read through vxtwitter" line "- Read through: vxtwitter"
check "it prints the vxtwitter text" has "Vx post 3001"
check "it shows the quote" has "> Vx post 3002"
check "it drops the quote of the quote" lacks "Vx post 3003"
check "it notes the thread is not available" has "The thread is not available from vxtwitter"
run 3001
check "a bare id asks vxtwitter under /i/" grep -qxF "/vx/i/status/3001" "$LOG"

echo "# a vxtwitter article is only a preview"
run https://x.com/ben_sample/status/6001
check "it shows the article title" line "## Article: Vx article"
check "it shows the preview text" has "Vx preview text"
check "it notes that only the preview is available" has "Only the article preview is available from vxtwitter"

echo "# fxtwitter answers without a post, vxtwitter answers HTML, syndication answers"
run https://x.com/cy_fiction/status/4001
check "it succeeds" test "$RC" -eq 0
check "it tried all three mirrors in order" test "$(cut -d'?' -f1 "$LOG")" = "/fx/2/thread/4001
/vx/cy_fiction/status/4001
/synd/tweet-result"
check "it sends a token to syndication" grep -qE '^/synd/tweet-result\?id=4001&lang=en&token=[0-9a-z]+$' "$LOG"
check "it says it read through syndication" line "- Read through: syndication"
check "an HTML answer from vxtwitter counts as a failure" test "$(grep -c . "$LOG")" -eq 3
check "it prints the syndication text" has "Syndication post text"
check "it lists the best MP4 of the video" has "- video: https://video.twimg.com/fake-synd.mp4"

echo "# every mirror fails"
run https://x.com/ada_example/status/5001
check "it exits 1" test "$RC" -eq 1
check "it prints nothing to stdout" test ! -s "$OUT"
check "it gives the fxtwitter reason" err_has "fxtwitter: no post in the answer (NOT_FOUND)"
check "it gives the vxtwitter reason" err_has "vxtwitter: no post in the answer"
check "it gives the syndication reason" err_has "syndication: HTTP 403"

echo "# refused before any request"
run https://x.com/i/article/2007138660165009408
check "an i/article URL fails" test "$RC" -ne 0
check "an i/article URL sends nothing" test "$(requests)" -eq 0
check "it asks for the URL of the post that published the article" err_has "the post that published the article"
run
check "no URL exits 2" test "$RC" -eq 2
check "no URL prints the usage" err_has "Usage:"
run https://x.com/ada_example
check "a profile URL exits 2" test "$RC" -eq 2
run https://example.com/ada_example/status/1001
check "another site exits 2" test "$RC" -eq 2
run https://x.com/ada_example/status/1001 --bogus
check "an unknown option exits 2" test "$RC" -eq 2
check "an unknown option sends nothing" test "$(requests)" -eq 0

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-x-read: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-x-read: all passed."
