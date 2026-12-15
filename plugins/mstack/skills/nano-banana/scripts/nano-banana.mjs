#!/usr/bin/env node
// Makes images from a text prompt, or edits local images, through the Gemini API's Nano Banana models, and saves them as PNG files.
//
//   node nano-banana.mjs "<prompt>" [--image PATH]... [--aspect W:H] [--size 1K|2K|4K|8K] [--count N] [--out PATH] [--model ID]
//
// The key comes from GEMINI_API_KEY or ~/.config/mstack/gemini-api-key. GEMINI_BASE_URL sends the requests to another server.
// Prints the absolute path of each saved file. Never overwrites a file: it checks every target before the first request.
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { basename, dirname, extname, join, resolve } from "node:path"
import { parseArgs } from "node:util"

const NAME = "nano-banana"
const KEY_ENV = "GEMINI_API_KEY"
const KEY_FILE = join(homedir(), ".config", "mstack", "gemini-api-key")
const MODEL_ENV = "GEMINI_IMAGE_MODEL"
const DEFAULT_MODEL = "gemini-nano-banana-3"
const BASE_URL = (process.env.GEMINI_BASE_URL || "https://generativelanguage.googleapis.com").replace(/\/+$/, "")
const API_REVISION = "2026-05-20"

// From here to "End of the shared part", the text is the same in openai-image.mjs and nano-banana.mjs.
const MIME = { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp" }

function fail(message, code = 1) {
  console.error(message)
  process.exit(code)
}

function readOptions(argv) {
  let parsed
  try {
    parsed = parseArgs({
      args: argv,
      allowPositionals: true,
      options: {
        image: { type: "string", multiple: true, default: [] },
        aspect: { type: "string" },
        size: { type: "string" },
        count: { type: "string", default: "1" },
        out: { type: "string", default: "" },
        model: { type: "string" },
      },
    })
  } catch (e) {
    fail(e.message)
  }
  const { values, positionals } = parsed
  if (positionals.length !== 1 || !positionals[0].trim()) fail('Give one prompt in quotes, such as "a red bicycle on a beach".')
  if (!/^\d+$/.test(values.count) || +values.count < 1 || +values.count > 10) fail(`--count takes a whole number from 1 to 10, not ${values.count}.`)
  const count = Number(values.count)
  return {
    prompt: positionals[0],
    images: values.image.map(readImage),
    aspect: values.aspect,
    size: values.size,
    count,
    files: targets(values.out, count),
    model: values.model || process.env[MODEL_ENV] || DEFAULT_MODEL,
  }
}

function readImage(path) {
  const mime = MIME[extname(path).toLowerCase()]
  if (!mime) fail(`--image ${path}: give a .png, .jpg, .jpeg, or .webp file.`)
  try {
    return { name: basename(path), mime, bytes: readFileSync(path) }
  } catch (e) {
    fail(`--image ${path}: cannot read it (${e.code || e.message}).`)
  }
}

function stamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, "0")
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`
}

// The absolute path of every file this run writes. Fails when one exists, before any paid request.
function targets(out, count) {
  let file = out
  if (!file || file.endsWith("/") || (existsSync(file) && statSync(file).isDirectory())) file = join(file, `${NAME}-${stamp()}.png`)
  const ext = extname(file)
  if (ext && ext.toLowerCase() !== ".png") fail(`--out ${out}: the images are PNG, so give a .png name.`)
  const stem = resolve(file.slice(0, file.length - ext.length))
  const files = count === 1 ? [`${stem}.png`] : Array.from({ length: count }, (_, i) => `${stem}-${i + 1}.png`)
  for (const f of files) if (existsSync(f)) fail(`${f} already exists. Pass another --out; this never overwrites a file.`)
  return files
}

function readKey() {
  const fromEnv = (process.env[KEY_ENV] || "").trim()
  if (fromEnv) return fromEnv
  let fromFile = ""
  try {
    fromFile = readFileSync(KEY_FILE, "utf8").trim()
  } catch {}
  if (fromFile) return fromFile
  fail(`No API key. Set ${KEY_ENV}, or save the key in ${KEY_FILE} and run: chmod 600 ${KEY_FILE}`, 2)
}

function redact(text, key) {
  return text.split(key).join("***")
}

async function post(url, init, key) {
  let res, text
  try {
    res = await fetch(url, { method: "POST", ...init })
    text = await res.text()
  } catch (e) {
    fail(redact(`Request to ${url} failed: ${e.cause?.message || e.message}`, key))
  }
  let body
  try {
    body = JSON.parse(text)
  } catch {}
  if (!res.ok) fail(redact(`HTTP ${res.status}: ${body?.error?.message || text.trim() || res.statusText}`, key))
  if (body === undefined) fail(`HTTP ${res.status}: the answer is not JSON.`)
  return body
}

function save(file, base64) {
  try {
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, Buffer.from(base64, "base64"), { flag: "wx" })
  } catch (e) {
    fail(`Cannot write ${file} (${e.code || e.message}).`)
  }
  console.log(file)
}
// End of the shared part.

function responseFormat({ size, aspect }) {
  const format = { type: "image", mime_type: "image/png" }
  if (aspect) {
    if (!/^\d+:\d+$/.test(aspect)) fail(`--aspect takes W:H, such as 16:9, not ${aspect}.`)
    format.aspect_ratio = aspect
  }
  if (size) {
    if (!/^[1248]k$/i.test(size)) fail(`--size takes 1K, 2K, 4K, or 8K, not ${size}.`)
    format.image_size = size.toUpperCase()
  }
  return format
}

const options = readOptions(process.argv.slice(2))
const input = options.images.length
  ? [
      { type: "text", text: options.prompt },
      ...options.images.map((image) => ({ type: "image", mime_type: image.mime, data: image.bytes.toString("base64") })),
    ]
  : options.prompt
const body = JSON.stringify({ model: options.model, input, response_format: responseFormat(options) })
const key = readKey()
const init = { headers: { "x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": API_REVISION }, body }
// The API takes no image count, so each file is one request, and it keeps the first image of each answer.
for (const file of options.files) {
  const answer = await post(`${BASE_URL}/v1beta/interactions`, init, key)
  const content = (answer.steps || []).filter((s) => s.type === "model_output").flatMap((s) => s.content || [])
  const image = content.find((c) => c.type === "image" && c.data)
  if (!image) {
    const said = content.filter((c) => c.type === "text").map((c) => c.text).join(" ")
    fail(`The API answered without an image.${said ? ` It said: ${said}` : ""}`)
  }
  save(file, image.data)
}
