#!/usr/bin/env bash
set -euo pipefail

# Tests plugins/mstack/skills/openai-image and nano-banana against a fake API
# server on 127.0.0.1: that only the user can start them, the requests each
# sends for a new image and for an edit, the files they save and never
# overwrite, where the model and the key come from, and that the key never
# leaks. It never calls a real API.
#
#   ./plugins/mstack/tests/test-image-skills.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
PLUGIN="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then kill "$SERVER_PID" 2>/dev/null || true; fi
  rm -rf "$SANDBOX"
}
trap cleanup EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME/.config/mstack"
unset OPENAI_API_KEY GEMINI_API_KEY OPENAI_IMAGE_MODEL GEMINI_IMAGE_MODEL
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

# A 1x1 PNG, the only image the fake server returns.
PNG_B64='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
export FAKE_PNG="$SANDBOX/fake.png"
node -e 'process.stdout.write(Buffer.from(process.argv[1], "base64"))' "$PNG_B64" >"$FAKE_PNG"

# The fake server logs each request as one JSON line and answers by path. A
# body containing FAIL gets a 401 whose message quotes the key it received, as
# some real APIs do; a body containing BLANK gets a 200 without an image.
LOG="$SANDBOX/requests.jsonl"
cat >"$SANDBOX/server.mjs" <<'EOF'
import { appendFileSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
const [portFile, log, png] = process.argv.slice(2)
const server = createServer((req, res) => {
  const chunks = []
  req.on("data", (c) => chunks.push(c))
  req.on("end", () => {
    const body = Buffer.concat(chunks)
    appendFileSync(log, JSON.stringify({ method: req.method, path: req.url, headers: req.headers, body: body.toString("base64") }) + "\n")
    const text = body.toString("latin1")
    const key = req.headers["x-goog-api-key"] || String(req.headers.authorization || "").replace(/^Bearer /, "")
    const send = (status, value) => {
      res.writeHead(status, { "content-type": "application/json" })
      res.end(JSON.stringify(value))
    }
    if (text.includes("FAIL")) return send(401, { error: { message: `Incorrect API key provided: ${key}.` } })
    const blank = text.includes("BLANK")
    if (req.method === "POST" && /^\/v1\/images\/(generations|edits)$/.test(req.url)) {
      const n = Number((/"n":(\d+)/.exec(text) || /name="n"\r\n\r\n(\d+)/.exec(text) || [0, 1])[1])
      return send(200, { data: blank ? [] : Array.from({ length: n }, () => ({ b64_json: png })) })
    }
    if (req.method === "POST" && req.url === "/v1beta/interactions") {
      const content = blank ? [{ type: "text", text: "I cannot draw that." }] : [{ type: "image", data: png }]
      return send(200, { steps: [{ type: "user_input" }, { type: "model_output", content }] })
    }
    send(404, { error: { message: `No route for ${req.method} ${req.url}` } })
  })
})
server.listen(0, "127.0.0.1", () => writeFileSync(portFile, String(server.address().port)))
EOF
node "$SANDBOX/server.mjs" "$SANDBOX/port" "$LOG" "$PNG_B64" &
SERVER_PID=$!
tries=0
while [[ ! -s "$SANDBOX/port" ]]; do
  tries=$((tries + 1))
  if [[ "$tries" -gt 100 ]]; then
    echo "test-image-skills: the fake server did not start." >&2
    exit 1
  fi
  sleep 0.1
done
PORT="$(cat "$SANDBOX/port")"
export OPENAI_BASE_URL="http://127.0.0.1:$PORT/v1" GEMINI_BASE_URL="http://127.0.0.1:$PORT"

# use <skill>: the table of what differs between the two skills. Each skill
# runs in its own folder, $WORK, which holds the input images.
use() {
  SKILL="$1"
  mkdir -p "$SANDBOX/work-$1"
  WORK="$(cd "$SANDBOX/work-$1" && pwd -P)"
  printf 'first input\0\377' >"$WORK/in.png"
  printf 'second input' >"$WORK/in2.webp"
  printf 'not an image' >"$WORK/notes.gif"
  SKILL_DIR="$PLUGIN/skills/$1"
  SCRIPT="$SKILL_DIR/scripts/$1.mjs"
  case "$1" in
    openai-image)
      KEY_ENV=OPENAI_API_KEY MODEL_ENV=OPENAI_IMAGE_MODEL DEFAULT_MODEL=gpt-image-2.6-sunburst
      KEY_FILE="$HOME/.config/mstack/openai-api-key"
      KEY=fake-openai-key-0001 AUTH_HEADER=authorization AUTH_VALUE="Bearer fake-openai-key-0001"
      GEN_PATH=/v1/images/generations EDIT_PATH=/v1/images/edits REQUESTS_FOR_TWO=1
      ;;
    nano-banana)
      KEY_ENV=GEMINI_API_KEY MODEL_ENV=GEMINI_IMAGE_MODEL DEFAULT_MODEL=gemini-nano-banana-3
      KEY_FILE="$HOME/.config/mstack/gemini-api-key"
      KEY=fake-gemini-key-0002 AUTH_HEADER=x-goog-api-key AUTH_VALUE=fake-gemini-key-0002
      GEN_PATH=/v1beta/interactions EDIT_PATH=/v1beta/interactions REQUESTS_FOR_TWO=2
      ;;
  esac
  export KEY AUTH_HEADER AUTH_VALUE
}

# run [NAME=value]... -- [script argument]...: runs the current skill's script
# from $WORK with the fake key set, after clearing the request log. Sets $RC,
# and writes the output to $OUT and $ERR.
OUT="$SANDBOX/out" ERR="$SANDBOX/err"
run() {
  local envs=("$KEY_ENV=$KEY")
  while [[ "$1" != -- ]]; do
    envs+=("$1")
    shift
  done
  shift
  : >"$LOG"
  (cd "$WORK" && env "${envs[@]}" node "$SCRIPT" "$@") >"$OUT" 2>"$ERR" && RC=0 || RC=$?
}

requests() { wc -l <"$LOG" | tr -d ' '; }

# logged <JavaScript expression>: true when it holds for the last request. In
# scope: r (the logged request), body (its raw bytes), json (the parsed body or
# null), text (the body as latin1), png (the fake PNG), key, fs.
logged() {
  node -e '
    const fs = require("fs")
    const lines = fs.readFileSync(process.argv[1], "utf8").trim().split("\n")
    const r = JSON.parse(lines[lines.length - 1])
    const body = Buffer.from(r.body, "base64")
    const text = body.toString("latin1")
    let json = null
    try { json = JSON.parse(text) } catch {}
    const png = fs.readFileSync(process.env.FAKE_PNG)
    const key = process.env.KEY
    process.exit(eval(process.argv[2]) ? 0 : 1)
  ' "$LOG" "$1"
}

# The key appears only in the auth header of every logged request.
key_only_in_auth_header() {
  node -e '
    const fs = require("fs")
    const key = process.env.KEY
    const ok = fs.readFileSync(process.argv[1], "utf8").trim().split("\n").every((line) => {
      const r = JSON.parse(line)
      const others = Object.entries(r.headers).filter(([name]) => name !== process.env.AUTH_HEADER)
      return r.headers[process.env.AUTH_HEADER] === process.env.AUTH_VALUE &&
        !r.path.includes(key) && !Buffer.from(r.body, "base64").includes(key) &&
        others.every(([, value]) => !String(value).includes(key))
    })
    process.exit(ok ? 0 : 1)
  ' "$LOG"
}

no_key_in_output() { ! grep -qF -- "$KEY" "$OUT" "$ERR"; }
same_as_png() { cmp -s "$FAKE_PNG" "$1"; }

shared_block() { awk '/^\/\/ From here to "End of the shared part"/{p=1} p{print} /^\/\/ End of the shared part\./{exit}' "$1"; }
check "both scripts carry the same shared part" \
  diff <(shared_block "$PLUGIN/skills/openai-image/scripts/openai-image.mjs") <(shared_block "$PLUGIN/skills/nano-banana/scripts/nano-banana.mjs")
check "the shared part is not empty" test -n "$(shared_block "$PLUGIN/skills/openai-image/scripts/openai-image.mjs")"

for skill in openai-image nano-banana; do
  use "$skill"
  echo "# $SKILL"

  frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' "$SKILL_DIR/SKILL.md")"
  check "the model cannot start /$SKILL by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"
  check "Codex cannot start \$$SKILL by itself" grep -qx '  allow_implicit_invocation: false' "$SKILL_DIR/agents/openai.yaml"

  # A new image.
  run -- "a red bicycle" --aspect 16:9 --out bike.png
  check "a new image succeeds" test "$RC" -eq 0
  check "it prints the saved absolute path" test "$(cat "$OUT")" = "$WORK/bike.png"
  check "the saved file is the image the API returned" same_as_png "$WORK/bike.png"
  check "a new image is one request" test "$(requests)" -eq 1
  check "it posts to $GEN_PATH" logged "r.method === 'POST' && r.path === '$GEN_PATH'"
  check "it sends the default model and the prompt" logged "json.model === '$DEFAULT_MODEL' && JSON.stringify(json).includes('a red bicycle')"
  check "the key is only in the auth header" key_only_in_auth_header
  check "the key is not printed" no_key_in_output
  check "the key is not in a saved file" test -z "$(grep -rlF -- "$KEY" "$WORK" || true)"

  # An edit of two local files.
  run -- "make it blue" --image in.png --image "$WORK/in2.webp" --out edited.png
  check "an edit succeeds" test "$RC" -eq 0
  check "the edited file is saved" same_as_png "$WORK/edited.png"
  check "an edit posts to $EDIT_PATH" logged "r.path === '$EDIT_PATH'"
  check "the key is only in the auth header of an edit" key_only_in_auth_header

  # Several images.
  run -- "a cat" --count 2 --out cats.png
  check "--count 2 succeeds" test "$RC" -eq 0
  check "--count 2 saves -1 and -2" test "$(cat "$OUT")" = "$WORK/cats-1.png
$WORK/cats-2.png"
  check "both files are the returned image" same_as_png "$WORK/cats-2.png"
  check "--count 2 is $REQUESTS_FOR_TWO request(s)" test "$(requests)" -eq "$REQUESTS_FOR_TWO"

  # Where the file goes without --out, and with a folder.
  run -- "a dog"
  check "without --out, the file is named after the skill and the time, in the current folder" \
    grep -qE "^$WORK/$SKILL-[0-9]{8}-[0-9]{6}\.png\$" "$OUT"
  check "the default file exists" same_as_png "$(cat "$OUT")"
  mkdir -p "$WORK/shots"
  run -- "a fox" --out shots
  check "--out with a folder puts the default name in it" grep -qE "^$WORK/shots/$SKILL-[0-9]{8}-[0-9]{6}\.png\$" "$OUT"
  run -- "a fox" --out new-folder/
  check "--out ending in / makes the folder" grep -qE "^$WORK/new-folder/$SKILL-[0-9]{8}-[0-9]{6}\.png\$" "$OUT"

  # The model.
  run "$MODEL_ENV=model-from-env" -- "a tree" --out tree1.png
  check "$MODEL_ENV picks the model" logged "json.model === 'model-from-env'"
  run "$MODEL_ENV=model-from-env" -- "a tree" --out tree2.png --model model-from-flag
  check "--model wins over $MODEL_ENV" logged "json.model === 'model-from-flag'"

  # The key.
  printf '  %s\n' "$KEY" >"$KEY_FILE"
  run "$KEY_ENV=" -- "a boat" --out boat.png
  check "without $KEY_ENV, the key comes from the file, trimmed" test "$RC" -eq 0
  check "the key from the file is only in the auth header" key_only_in_auth_header
  rm "$KEY_FILE"
  run "$KEY_ENV=" -- "a boat" --out boat2.png
  check "without any key it exits 2" test "$RC" -eq 2
  check "the message names the key file" grep -qF -- "$KEY_FILE" "$ERR"
  check "the message names $KEY_ENV" grep -qF -- "$KEY_ENV" "$ERR"
  check "the message suggests chmod 600" grep -qF -- "chmod 600" "$ERR"
  check "without any key it sends nothing" test "$(requests)" -eq 0
  check "without any key it saves nothing" test ! -e "$WORK/boat2.png"

  # API errors.
  run -- "FAIL on purpose" --out failed.png
  check "an HTTP error exits 1" test "$RC" -eq 1
  check "an HTTP error prints the status and the message" grep -q '^HTTP 401: Incorrect API key provided: \*\*\*\.$' "$ERR"
  check "the key quoted in an API error is not printed" no_key_in_output
  check "an HTTP error saves nothing" test ! -e "$WORK/failed.png"
  run -- "BLANK please" --out blank.png
  check "an answer without an image exits 1" test "$RC" -eq 1
  check "an answer without an image says so" grep -q 'without an image' "$ERR"

  # Never overwrite.
  printf 'keep me' >"$WORK/keep.png"
  run -- "anything" --out keep.png
  check "an existing file is refused" test "$RC" -eq 1
  check "the refusal names the file" grep -qF -- "$WORK/keep.png" "$ERR"
  check "an existing file means no request" test "$(requests)" -eq 0
  check "the existing file is unchanged" test "$(cat "$WORK/keep.png")" = "keep me"
  printf 'keep me' >"$WORK/pair-2.png"
  run -- "anything" --count 2 --out pair.png
  check "an existing -2 file refuses the whole run" test "$RC" -eq 1
  check "and sends nothing" test "$(requests)" -eq 0
  check "and writes no -1 file" test ! -e "$WORK/pair-1.png"

  # Bad arguments, refused before any request.
  run -- "anything" --image notes.gif --out gif.png
  check "an --image that is not png, jpg, or webp is refused" test "$RC" -eq 1
  run -- "anything" --count 11 --out eleven.png
  check "--count above 10 is refused" test "$RC" -eq 1
  run -- "anything" --out picture.jpg
  check "an --out that is not .png is refused" test "$RC" -eq 1
  check "bad arguments send nothing" test "$(requests)" -eq 0
done

echo "# openai-image request fields"
use openai-image
run -- "a red bicycle" --aspect 16:9 --out wide.png
check "--aspect 16:9 asks for 1536x864, one PNG" \
  logged "json.size === '1536x864' && json.n === 1 && json.output_format === 'png' && json.prompt === 'a red bicycle'"
run -- "a tall tower" --aspect 2:3 --out tall.png
check "--aspect 2:3 asks for 1024x1536" logged "json.size === '1024x1536'"
run -- "a window" --aspect 7:5 --out window.png
check "--aspect 7:5 rounds the short side to a multiple of 16, 1536x1104" logged "json.size === '1536x1104'"
run -- "a square" --out square.png
check "no --aspect or --size asks for auto" logged "json.size === 'auto'"
run -- "a square" --size 1024x1024 --count 3 --out three.png
check "--size and --count pass through" logged "json.size === '1024x1024' && json.n === 3"
run -- "make it blue" --image in.png --image in2.webp --out multi.png
check "an edit sends one image[] part per file, with its type and bytes" logged "
  r.headers['content-type'].startsWith('multipart/form-data') &&
  (text.match(/name=\"image\\[\\]\"/g) || []).length === 2 &&
  text.includes('filename=\"in.png\"\r\nContent-Type: image/png') &&
  text.includes('filename=\"in2.webp\"\r\nContent-Type: image/webp') &&
  body.includes(fs.readFileSync('$WORK/in.png')) && body.includes(fs.readFileSync('$WORK/in2.webp'))"
check "an edit sends the other fields as form fields" logged "
  ['model', 'prompt', 'n', 'size', 'output_format'].every((f) => text.includes('name=\"' + f + '\"')) &&
  text.includes('$DEFAULT_MODEL') && text.includes('make it blue')"
run -- "a banner" --aspect 4:1 --out banner.png
check "--aspect 4:1 is refused" test "$RC" -eq 1
check "--aspect 4:1 sends nothing" test "$(requests)" -eq 0
run -- "a banner" --aspect 16:9 --size 1024x1024 --out both.png
check "--size with --aspect is refused before any request" test "$RC" -eq 1 -a "$(requests)" -eq 0

echo "# nano-banana request fields"
use nano-banana
run -- "a red bicycle" --out plain.png
check "a new image sends the prompt as the input and asks for PNG" \
  logged "json.input === 'a red bicycle' && JSON.stringify(json.response_format) === '{\"type\":\"image\",\"mime_type\":\"image/png\"}'"
check "it sends the API revision and JSON content type" \
  logged "r.headers['api-revision'] === '2026-05-20' && r.headers['content-type'] === 'application/json'"
run -- "a red bicycle" --aspect 16:9 --size 2k --out wide.png
check "--aspect and --size go into response_format, the size in capitals" \
  logged "json.response_format.aspect_ratio === '16:9' && json.response_format.image_size === '2K'"
run -- "make it blue" --image in.png --image in2.webp --out multi.png
check "an edit sends the text, then each image with its type and base64 bytes" logged "
  json.input.length === 3 &&
  json.input[0].type === 'text' && json.input[0].text === 'make it blue' &&
  json.input[1].type === 'image' && json.input[1].mime_type === 'image/png' &&
  json.input[1].data === fs.readFileSync('$WORK/in.png').toString('base64') &&
  json.input[2].mime_type === 'image/webp' && json.input[2].data === fs.readFileSync('$WORK/in2.webp').toString('base64')"
run -- "a banner" --size 3K --out bad-size.png
check "--size other than 1K, 2K, 4K, or 8K is refused before any request" test "$RC" -eq 1 -a "$(requests)" -eq 0
run -- "a banner" --aspect wide --out bad-aspect.png
check "--aspect that is not W:H is refused before any request" test "$RC" -eq 1 -a "$(requests)" -eq 0
run -- "BLANK please" --out blank2.png
check "an answer with only text passes that text on" grep -q 'I cannot draw that' "$ERR"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-image-skills: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-image-skills: all passed."
