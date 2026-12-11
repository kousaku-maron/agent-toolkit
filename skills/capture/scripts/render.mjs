#!/usr/bin/env node
// 撮影フォルダから動画を作る。1つなら操作の動画、2つなら左右の比較になる。
//   node render.mjs <出力> <撮影フォルダ> [<もう1つの撮影フォルダ>]
// 出力の拡張子は、ブラウザが書き出せる形式に合わせて付ける（H.264 の .mp4、だめなら VP9 の .webm）。
import { createHash } from "node:crypto"
import { readFile, writeFile } from "node:fs/promises"
import { basename, join, resolve } from "node:path"
import { CaptureError, launch } from "./browser.mjs"
import { alignScenes, takeTime, videoTime } from "./timeline.mjs"

const MAX_BYTES = 10_000_000 // GitHub の無料プランで添付できる動画の上限
const ORIGIN = "http://capture.localhost"

async function main() {
	const [out, ...dirs] = process.argv.slice(2)
	if (!out || dirs.length < 1 || dirs.length > 2) throw new CaptureError("使い方: node render.mjs <出力> <撮影フォルダ> [<もう1つの撮影フォルダ>]")
	const takes = await Promise.all(dirs.map(async (d) => JSON.parse(await readFile(join(d, "take.json"), "utf8"))))
	const sides = takes.map((t) => t.side)
	if (takes.length === 2 && sides.join() !== "before,after") throw new CaptureError("比較は --side before の撮影、--side after の撮影の順に渡す")
	if (takes.length === 2 && JSON.stringify(takes[0].viewport) !== JSON.stringify(takes[1].viewport)) throw new CaptureError("修正前と修正後で画面の大きさが違う。台本の viewport をそろえて撮り直す")
	const scenes = alignScenes(takes.map(sceneStarts), takes.map((t) => t.duration))
	const duration = scenes.at(-1).start + scenes.at(-1).length

	const browser = await launch()
	try {
		const page = await browser.newPage()
		await page.route(`${ORIGIN}/**`, async (route) => {
			const [, take, file] = new URL(route.request().url()).pathname.split("/")
			if (!file) return route.fulfill({ contentType: "text/html", body: "<!doctype html>" })
			return route.fulfill({ contentType: "image/jpeg", body: await readFile(join(dirs[take], basename(file))) })
		})
		await page.goto(ORIGIN)
		await page.addScriptTag({ content: `const takeTime = ${takeTime}` })
		const { base64, type } = await page.evaluate(draw, { takes, scenes, duration, bits: Math.min(4e6, (MAX_BYTES * 0.8 * 8) / (duration / 1000)) })
		const video = Buffer.from(base64, "base64")
		if (video.length > MAX_BYTES) throw new CaptureError(`動画が ${mb(video.length)} で、上限の ${mb(MAX_BYTES)} を超えた。台本を短くする`)
		const file = resolve(out.replace(/\.(mp4|webm)$/, "") + (type.startsWith("video/mp4") ? ".mp4" : ".webm"))
		await writeFile(file, video)
		console.log(`動画: ${file}\n形式: ${type}\n長さ: ${(duration / 1000).toFixed(1)}秒\n容量: ${mb(video.length)}\nsha256: ${createHash("sha256").update(video).digest("hex")}`)
		if (!type.startsWith("video/mp4")) console.log("注意: このブラウザは H.264 を書き出せない。webm は古い Safari で再生できないことがある")
		console.log("動画の中の時刻(秒):")
		takes.forEach((take, i) => {
			for (const e of take.events) console.log(`  ${(videoTime(scenes, i, e.t) / 1000).toFixed(1)}\t${take.side ?? ""}\t${e.type}\t${e.text ?? (e.type === "frame" && !e.rect ? "外す" : "")}`)
		})
	} finally {
		await browser.close()
	}
}

// 最初の say より前も、最初の場面に含める。
const sceneStarts = (take) => take.events.filter((e) => e.type === "say").map((e, i) => (i === 0 ? 0 : e.t))
const mb = (n) => `${(n / 1e6).toFixed(2)}MB`

// ブラウザの中で動く。ここより外の変数は takeTime だけ使える。
async function draw({ takes, scenes, duration, bits }) {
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

	// 拡大は、撮った画面のどこを切り出すかで表す。ページの形には左右されない。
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
		return { take, i, whole, crops, moves, says: of("say"), frames: of("frame"), presses: of("press"), images: new Map() }
	})

	const load = async (p, n) => {
		const f = p.take.frames[n]
		if (!f || p.images.has(n)) return
		p.images.set(n, null)
		const res = await fetch(`/${p.i}/${f.file}`)
		p.images.set(n, await createImageBitmap(await res.blob()))
	}
	const frameAt = (p, t) => Math.max(0, p.take.frames.findLastIndex((f) => f.t <= t))

	const paint = (p, t) => {
		const x0 = p.i * (pane.w + gap)
		const n = frameAt(p, t)
		for (const [k, image] of p.images) {
			if (k < n && p.images.get(n) && image) {
				image.close()
				p.images.delete(k)
			}
		}
		for (let k = n; k < n + 6; k++) void load(p, k)
		const image = p.images.get(n) ?? p.shown
		if (p.images.get(n)) p.shown = image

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
			g.strokeRect(X(rect.x) - 4, Y(rect.y) - 4, rect.width * s + 8, rect.height * s + 8)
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
		const text = last(p.says, t)?.text
		if (text) write(text, x0 + pane.w / 2, head + pane.h + foot / 2, captionSize, "#fff")
	}

	const captionSize = 32
	g.font = font(captionSize)
	for (const { text } of players.flatMap((p) => p.says)) {
		if (g.measureText(text).width > pane.w - 32) throw new Error(`字幕が長くて入らない: ${text}`)
	}
	for (const p of players) {
		await Promise.all([0, 1, 2, 3].map((n) => load(p, n)))
	}
	const render = (t) => {
		g.fillStyle = "#1f2329"
		g.fillRect(0, 0, canvas.width, canvas.height)
		for (const p of players) paint(p, takeTime(scenes, p.i, t))
	}
	render(0)

	const type = ["video/mp4;codecs=avc1.640028", "video/webm;codecs=vp9"].find((m) => MediaRecorder.isTypeSupported(m))
	const recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: bits })
	const chunks = []
	recorder.ondataavailable = (e) => chunks.push(e.data)
	const stopped = new Promise((done) => (recorder.onstop = done))
	recorder.start()
	const start = performance.now()
	await new Promise((done) => {
		const tick = () => {
			const t = performance.now() - start
			render(Math.min(t, duration))
			if (t < duration) requestAnimationFrame(tick)
			else done()
		}
		tick()
	})
	recorder.stop()
	await stopped
	const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer())
	let text = ""
	for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768))
	return { base64: btoa(text), type }
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
