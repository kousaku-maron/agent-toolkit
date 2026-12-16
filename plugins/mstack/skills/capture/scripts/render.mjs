#!/usr/bin/env node
// Makes a video or still from capture folders. One folder gives the actions alone; two give a side-by-side comparison.
//   node render.mjs <output> <capture folder> [<other capture folder>]
// Encodes frame by frame with the browser's WebCodecs, faster than real time. The output extension follows the codec the browser
// can encode (.mp4 with H.264, else .webm with VP9).
// A .png output turns the scenario's cover() scene into one still. Without cover(), it uses the last scene.
import { readFile, writeFile } from "node:fs/promises"
import { basename, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { CaptureError, launch } from "./browser.mjs"
import { alignScenes, takeTime, videoTime } from "./timeline.mjs"

const MAX_BYTES = 10_000_000 // the largest video or image GitHub's free plan can attach
const READ_PER_SECOND = 16 // caption reading speed in characters per second, counting full-width characters as two. A rough guide
const ORIGIN = "http://capture.localhost" // WebCodecs needs a secure context, which localhost is
const FPS = 30
// Packs the encoded frames into an mp4 or webm file. vendor/mediabunny/SOURCE.md says where it comes from and how to update it.
const MEDIABUNNY = fileURLToPath(new URL("../vendor/mediabunny/mediabunny.min.mjs", import.meta.url))

async function main() {
	const [out, ...dirs] = process.argv.slice(2)
	if (!out || dirs.length < 1 || dirs.length > 2) throw new CaptureError("usage: node render.mjs <output> <capture folder> [<other capture folder>]")
	const takes = await Promise.all(dirs.map(async (d) => JSON.parse(await readFile(join(d, "take.json"), "utf8"))))
	const sides = takes.map((t) => t.side)
	if (takes.length === 2 && sides.join() !== "before,after") throw new CaptureError("for a comparison, pass the --side before take, then the --side after take")
	if (takes.length === 2 && JSON.stringify(takes[0].viewport) !== JSON.stringify(takes[1].viewport)) throw new CaptureError("the screen sizes differ before and after the fix. Use the same viewport in the scenario and recapture")
	const scenes = alignScenes(takes.map(sceneStarts), takes.map((t) => t.duration))
	const duration = scenes.at(-1).start + scenes.at(-1).length
	const still = out.endsWith(".png")
	// Before and after progress slightly differently, so a comparison uses each take's own cover() time.
	const covers = takes.map((t) => t.events.findLast((e) => e.type === "cover")?.t)
	if (new Set(covers.map((t) => t === undefined)).size > 1) throw new CaptureError("cover() is called on only one side of before and after. Call it on both")
	const cover = covers[0] !== undefined ? covers : still ? takes.map((t) => t.duration) : null

	const browser = await launch()
	try {
		const page = await browser.newPage()
		await page.route(`${ORIGIN}/**`, async (route) => {
			const [, take, file] = new URL(route.request().url()).pathname.split("/")
			if (take === "mediabunny.mjs") return route.fulfill({ contentType: "text/javascript", body: await readFile(MEDIABUNNY) })
			if (!file) return route.fulfill({ contentType: "text/html", body: "<!doctype html>" })
			return route.fulfill({ contentType: "image/jpeg", body: await readFile(join(dirs[take], basename(file))) })
		})
		await page.goto(ORIGIN)
		await page.addScriptTag({ content: `const takeTime = ${takeTime}` })
		const { base64, type } = await page.evaluate(draw, { takes, scenes, duration, cover, still, fps: FPS, bits: Math.floor(Math.min(4e6, (MAX_BYTES * 0.8 * 8) / (duration / 1000))) })
		const video = Buffer.from(base64, "base64")
		if (video.length > MAX_BYTES) throw new CaptureError(`the output is ${mb(video.length)}, over the ${mb(MAX_BYTES)} limit. Shorten the scenario`)
		const file = resolve(out.replace(/\.(mp4|webm)$/, "") + (still ? "" : type.startsWith("video/mp4") ? ".mp4" : ".webm"))
		await writeFile(file, video)
		console.log(`File: ${file}\nFormat: ${type}\nSize: ${mb(video.length)}`)
		if (still) return
		console.log(`Length: ${(duration / 1000).toFixed(1)}s`)
		scenes.forEach((scene, i) => {
			const text = takes.map((t) => t.events.filter((e) => e.type === "say")[i].text).reduce((a, b) => (readLength(b) > readLength(a) ? b : a))
			if (scene.length < (readLength(text) / READ_PER_SECOND) * 1000) console.log(`Warning: not enough time to read the caption (${(scene.length / 1000).toFixed(1)}s): ${text}`)
		})
		if (!type.startsWith("video/mp4")) console.log("Warning: this browser cannot write H.264. Older Safari may not play webm")
		console.log("Times in the video (s):")
		takes.forEach((take, i) => {
			for (const e of take.events) console.log(`  ${(videoTime(scenes, i, e.t) / 1000).toFixed(1)}\t${take.side ?? ""}\t${e.type}\t${e.text ?? (e.type === "frame" && !e.rect ? "off" : "")}`)
		})
	} finally {
		await browser.close()
	}
}

// Time before the first say belongs to the first scene.
const sceneStarts = (take) => take.events.filter((e) => e.type === "say").map((e, i) => (i === 0 ? 0 : e.t))
const mb = (n) => `${(n / 1e6).toFixed(2)}MB`
const readLength = (text) => [...text].reduce((n, c) => n + (/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/.test(c) ? 2 : 1), 0)

// Runs in the browser. Of the variables outside it, only takeTime is available.
async function draw({ takes, scenes, duration, cover, still, fps, bits }) {
	const compare = takes.length === 2
	const pane = { w: compare ? 960 : 1280 }
	pane.h = Math.round((pane.w * takes[0].viewport.height) / takes[0].viewport.width / 2) * 2
	const gap = compare ? 8 : 0
	const head = compare ? 56 : 0
	const foot = 72
	const font = (px) => `700 ${px}px "Noto Sans CJK JP","Noto Sans JP","Hiragino Sans","Yu Gothic",sans-serif`
	const canvas = document.createElement("canvas")
	canvas.width = pane.w * takes.length + gap
	canvas.height = head + pane.h + foot
	const g = canvas.getContext("2d")
	const ease = (p) => (p < 0.5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2)
	const mix = (a, b, p) => a + (b - a) * p
	const last = (list, t) => list.findLast((e) => e.t <= t)

	// A zoom is the region cut out of the captured screen, so the page layout does not affect it.
	const players = takes.map((take, i) => {
		const of = (type) => take.events.filter((e) => e.type === type)
		const { width: W, height: H } = take.viewport
		const whole = { x: 0, y: 0, width: W, height: H }
		const crops = of("zoom").map((e, k, all) => ({ ...e, from: all[k - 1]?.crop ?? whole }))
		let hand = { x: W / 2, y: H / 2 }
		const moves = of("move").map((e) => {
			const move = { ...e, from: hand }
			hand = { x: e.x, y: e.y }
			return move
		})
		return { take, i, whole, crops, moves, says: of("say"), frames: of("frame"), presses: of("press"), keys: of("key"), fasts: of("fast"), images: new Map() }
	})

	// images holds each frame's loading ImageBitmap. A frame is loaded before it is painted, and a few after it ahead of time.
	const load = (p, n) => {
		const f = p.take.frames[n]
		if (f && !p.images.has(n)) p.images.set(n, fetch(`/${p.i}/${f.file}`).then(async (res) => createImageBitmap(await res.blob())))
		return p.images.get(n)
	}
	const frameAt = (p, t) => Math.max(0, p.take.frames.findLastIndex((f) => f.t <= t))
	const ready = async (p, t) => {
		const n = frameAt(p, t)
		for (const [k, image] of p.images) {
			if (k < n) {
				void image.then((b) => b.close())
				p.images.delete(k)
			}
		}
		for (let k = n + 1; k < n + 6; k++) void load(p, k)
		p.image = await load(p, n)
	}

	const paint = (p, t) => {
		const x0 = p.i * (pane.w + gap)
		const image = p.image

		const zoom = last(p.crops, t)
		const e = zoom ? ease(Math.min(1, (t - zoom.t) / zoom.ms)) : 1
		const crop = zoom ? Object.fromEntries(["x", "y", "width", "height"].map((k) => [k, mix(zoom.from[k], zoom.crop[k], e)])) : p.whole
		const s = pane.w / crop.width
		const px = image.width / p.take.viewport.width
		g.save()
		g.beginPath()
		g.rect(x0, head, pane.w, pane.h)
		g.clip()
		g.drawImage(image, crop.x * px, crop.y * px, crop.width * px, crop.height * px, x0, head, pane.w, pane.h)
		const X = (x) => x0 + (x - crop.x) * s
		const Y = (y) => head + (y - crop.y) * s

		const rect = last(p.frames, t)?.rect
		if (rect) {
			g.strokeStyle = "#e74c3c"
			g.lineWidth = 4
			// Show all four sides of the frame, even for an element that reaches the screen edge.
			const [left, top] = [Math.max(x0 + 2, X(rect.x) - 4), Math.max(head + 2, Y(rect.y) - 4)]
			const right = Math.min(x0 + pane.w - 2, X(rect.x + rect.width) + 4)
			const bottom = Math.min(head + pane.h - 2, Y(rect.y + rect.height) + 4)
			g.strokeRect(left, top, right - left, bottom - top)
		}
		const move = last(p.moves, t)
		if (move) {
			const m = ease(Math.min(1, (t - move.t) / move.ms))
			const at = [X(mix(move.from.x, move.x, m)), Y(mix(move.from.y, move.y, m))]
			const press = last(p.presses, t)
			if (press && t - press.t < 600) {
				g.fillStyle = "rgba(255,0,0,.55)"
				g.beginPath()
				g.arc(...at, 20, 0, 7)
				g.fill()
			}
			g.translate(...at)
			g.fillStyle = "#111"
			g.strokeStyle = "#fff"
			g.lineWidth = 2.5
			const arrow = new Path2D("M0 0V25L6 19.5L10 28.5L14.5 26.5L10.5 17.5H18.5Z")
			g.stroke(arrow)
			g.fill(arrow)
		}
		g.restore()

		const write = (text, x, y, size, color) => {
			g.font = font(size)
			g.fillStyle = color
			g.textAlign = "center"
			g.textBaseline = "middle"
			g.fillText(text, x, y)
		}
		if (compare) {
			g.fillStyle = p.take.side === "before" ? "#c0392b" : "#1e8449"
			g.beginPath()
			g.roundRect(x0 + pane.w / 2 - 80, 6, 160, 44, 8)
			g.fill()
			write(p.take.side === "before" ? "修正前" : "修正後", x0 + pane.w / 2, 29, 30, "#fff")
		}
		const text = (last(p.says, t) ?? p.says[0]).text
		// Keep the border with the caption band visible even when the bottom of the screen is dark.
		g.fillStyle = "#8a929e"
		g.fillRect(x0, head + pane.h, pane.w, 2)
		const line = head + pane.h + foot / 2
		write(text, x0 + pane.w / 2, line, captionSize, "#fff")
		// Show key presses and fast-forwards beside the caption so they do not cover the screen.
		const note = (label, x, color) => {
			g.fillStyle = color
			g.beginPath()
			g.roundRect(x, line - 20, NOTE, 40, 8)
			g.fill()
			g.font = font(22)
			g.fillStyle = "#fff"
			g.fillText(label, x + NOTE / 2, line, NOTE - 16)
		}
		const key = last(p.keys, t)
		if (key && t - key.t < 1500) note(key.text, x0 + pane.w - NOTE - 12, "#5b6472")
		const fast = last(p.fasts, t)
		if (fast && t - fast.t < fast.ms) note(`▶▶ ${fast.text}`, x0 + 12, "#b9770e")
	}

	const captionSize = 32
	const NOTE = 200
	g.font = font(captionSize)
	for (const p of players) {
		const room = pane.w - 32 - (p.keys.length || p.fasts.length ? NOTE * 2 : 0)
		const long = p.says.find(({ text }) => g.measureText(text).width > room)
		if (long) throw new Error(`caption too long to fit: ${long.text}`)
	}
	// times holds each take's time.
	const render = async (times) => {
		await Promise.all(players.map((p) => ready(p, times[p.i])))
		g.fillStyle = "#1f2329"
		g.fillRect(0, 0, canvas.width, canvas.height)
		for (const p of players) paint(p, times[p.i])
	}
	const timesAt = (t) => takes.map((_, i) => takeTime(scenes, i, t))
	const encode = async (blob, type) => {
		const bytes = new Uint8Array(await blob.arrayBuffer())
		let text = ""
		for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768))
		return { base64: btoa(text), type }
	}

	if (still) {
		await render(cover)
		return encode(await new Promise((done) => canvas.toBlob(done, "image/png")), "image/png")
	}

	if (typeof VideoEncoder === "undefined") throw new Error("this browser has no WebCodecs VideoEncoder. Use Chrome or Chromium 94 or later")
	const { BufferTarget, CanvasSource, Mp4OutputFormat, Output, WebmOutputFormat, canEncodeVideo } = await import("/mediabunny.mjs")
	const size = { width: canvas.width, height: canvas.height, bitrate: bits }
	const codec = (await canEncodeVideo("avc", size)) ? "avc" : (await canEncodeVideo("vp9", size)) ? "vp9" : null
	if (!codec) throw new Error("this browser can encode neither H.264 nor VP9")
	const output = new Output({ format: codec === "avc" ? new Mp4OutputFormat({ fastStart: "in-memory" }) : new WebmOutputFormat(), target: new BufferTarget() })
	const source = new CanvasSource(canvas, { codec, bitrate: bits })
	output.addVideoTrack(source, { frameRate: fps })
	await output.start()
	// Video lists and the pre-play view use the first frame, so the cover() scene fills the first frame.
	let at = 0
	const add = async (times) => {
		await render(times)
		await source.add(at / fps, 1 / fps)
		at++
	}
	if (cover !== null) await add(cover)
	for (let k = 0; k * 1000 < duration * fps; k++) await add(timesAt((k * 1000) / fps))
	await add(timesAt(duration))
	await output.finalize()
	return encode(new Blob([output.target.buffer]), codec === "avc" ? "video/mp4" : "video/webm")
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
