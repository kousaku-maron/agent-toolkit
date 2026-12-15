#!/usr/bin/env node
// Makes images from a text prompt, or edits local images, through the OpenAI Images API, and saves them as PNG files.
//
//   node openai-image.mjs "<prompt>" [--image PATH]... [--aspect W:H] [--size auto|WxH] [--count N] [--out PATH] [--model ID]
//
// The key comes from OPENAI_API_KEY or ~/.config/mstack/openai-api-key. OPENAI_BASE_URL sends the requests to another server.
// Prints the absolute path of each saved file. Never overwrites a file: it checks every target before the request.
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { basename, dirname, extname, join, resolve } from "node:path"
import { parseArgs } from "node:util"

const NAME = "openai-image"
const KEY_ENV = "OPENAI_API_KEY"
const KEY_FILE = join(homedir(), ".config", "mstack", "openai-api-key")
const MODEL_ENV = "OPENAI_IMAGE_MODEL"
const DEFAULT_MODEL = "gpt-image-2.6-sunburst"
const BASE_URL = (process.env.OPENAI_BASE_URL || "https://api.openai.com/v1").replace(/\/+$/, "")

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

// The API's size: auto, WxH, or an --aspect turned into a size with the long side 1536 and the short side a multiple of 16.
function sizeFor({ size, aspect }) {
  if (size && aspect) fail("Pass --size or --aspect, not both.")
  if (size) {
    if (size !== "auto" && !/^\d+x\d+$/.test(size)) fail(`--size takes auto or WIDTHxHEIGHT, such as 1536x1024, not ${size}.`)
    return size
  }
  if (!aspect) return "auto"
  const m = /^(\d+):(\d+)$/.exec(aspect)
  const [w, h] = m ? [Number(m[1]), Number(m[2])] : [0, 0]
  if (!w || !h) fail(`--aspect takes W:H, such as 16:9, not ${aspect}.`)
  const long = Math.max(w, h)
  const short = Math.min(w, h)
  if (long > 3 * short) fail(`--aspect ${aspect}: the API takes ratios from 1:3 to 3:1.`)
  if (w === h) return "1024x1024"
  const side = Math.round((1536 * short) / long / 16) * 16
  return w > h ? `1536x${side}` : `${side}x1536`
}

const options = readOptions(process.argv.slice(2))
const fields = { model: options.model, prompt: options.prompt, n: options.count, size: sizeFor(options), output_format: "png" }
const key = readKey()
const headers = { Authorization: `Bearer ${key}` }
let request
if (options.images.length) {
  const form = new FormData()
  for (const [name, value] of Object.entries(fields)) form.append(name, String(value))
  for (const image of options.images) form.append("image[]", new Blob([image.bytes], { type: image.mime }), image.name)
  request = { url: `${BASE_URL}/images/edits`, init: { headers, body: form } }
} else {
  request = {
    url: `${BASE_URL}/images/generations`,
    init: { headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(fields) },
  }
}
const answer = await post(request.url, request.init, key)
const images = (answer.data || []).map((d) => d.b64_json).filter(Boolean)
if (!images.length) fail("The API answered without an image.")
images.slice(0, options.files.length).forEach((image, i) => save(options.files[i], image))
