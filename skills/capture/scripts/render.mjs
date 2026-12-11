#!/usr/bin/env node
// 撮影フォルダから動画か静止画を作る。1つなら操作だけ、2つなら左右の比較になる。
//   node render.mjs <出力> <撮影フォルダ> [<もう1つの撮影フォルダ>]
// 出力の拡張子は、ブラウザが書き出せる形式に合わせて付ける（H.264 の .mp4、だめなら VP9 の .webm）。
// 出力を .png にすると、台本の cover() の場面を1枚の静止画にする。cover() がなければ最後の場面。
import { readFile, writeFile } from "node:fs/promises"
import { basename, join, resolve } from "node:path"
import { CaptureError, launch } from "./browser.mjs"
import { alignScenes, takeTime, videoTime } from "./timeline.mjs"

const MAX_BYTES = 10_000_000 // GitHub の無料プランで添付できる動画と画像の上限
const READ_PER_SECOND = 8 // 字幕を読める速さ（文字）。目安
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
	const still = out.endsWith(".png")
	// 前後で進み方が少し違うので、比較では、それぞれの撮影の cover() の時刻を使う。
	const covers = takes.map((t) => t.events.findLast((e) => e.type === "cover")?.t)
	if (new Set(covers.map((t) => t === undefined)).size > 1) throw new CaptureError("cover() が、修正前と修正後の片方にしかない。両方で呼ぶ")
	const cover = covers[0] !== undefined ? covers : still ? takes.map((t) => t.duration) : null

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
		const { base64, type } = await page.evaluate(draw, { takes, scenes, duration, cover, still, bits: Math.min(4e6, (MAX_BYTES * 0.8 * 8) / (duration / 1000)) })
		const video = Buffer.from(base64, "base64")
		if (video.length > MAX_BYTES) throw new CaptureError(`出力が ${mb(video.length)} で、上限の ${mb(MAX_BYTES)} を超えた。台本を短くする`)
		const file = resolve(out.replace(/\.(mp4|webm)$/, "") + (still ? "" : type.startsWith("video/mp4") ? ".mp4" : ".webm"))
		await writeFile(file, video)
		console.log(`ファイル: ${file}\n形式: ${type}\n容量: ${mb(video.length)}`)
		if (still) return
		console.log(`長さ: ${(duration / 1000).toFixed(1)}秒`)
		scenes.forEach((scene, i) => {
			const text = takes.map((t) => t.events.filter((e) => e.type === "say")[i].text).reduce((a, b) => (b.length > a.length ? b : a))
			if (scene.length < (text.length / READ_PER_SECOND) * 1000) console.log(`注意: 字幕を読む時間が足りない（${(scene.length / 1000).toFixed(1)}秒）: ${text}`)
		})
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
async function draw({ takes, scenes, duration, cover, still, bits }) {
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
		return { take, i, whole, crops, moves, says: of("say"), frames: of("frame"), presses: of("press"), keys: of("key"), fasts: of("fast"), images: new Map() }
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
			// 画面の端まである要素でも、枠の4辺を見せる。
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
		// 画面の下の端が暗くても、字幕の帯との境目が分かるようにする。
		g.fillStyle = "#8a929e"
		g.fillRect(x0, head + pane.h, pane.w, 2)
		const line = head + pane.h + foot / 2
		write(text, x0 + pane.w / 2, line, captionSize, "#fff")
		// キー操作と早送りは画面を隠さないよう、字幕の左右に出す。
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
		if (long) throw new Error(`字幕が長くて入らない: ${long.text}`)
	}
	// times は、撮影ごとの時刻。
	const render = (times) => {
		g.fillStyle = "#1f2329"
		g.fillRect(0, 0, canvas.width, canvas.height)
		for (const p of players) paint(p, times[p.i])
	}
	const timesAt = (t) => takes.map((_, i) => takeTime(scenes, i, t))
	const show = async (times) => {
		for (const p of players) {
			for (const image of p.images.values()) image?.close()
			p.images.clear()
			const n = frameAt(p, times[p.i])
			await Promise.all([n, n + 1, n + 2, n + 3].map((k) => load(p, k)))
		}
		render(times)
	}
	const encode = async (blob, type) => {
		const bytes = new Uint8Array(await blob.arrayBuffer())
		let text = ""
		for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768))
		return { base64: btoa(text), type }
	}

	// 動画の一覧や再生前の表示には、最初のコマが使われる。見てほしい場面を1コマだけ先に出す。
	let poster
	if (cover !== null) {
		await show(cover)
		if (still) return encode(await new Promise((done) => canvas.toBlob(done, "image/png")), "image/png")
		poster = await createImageBitmap(canvas)
	}
	await show(timesAt(0))
	if (poster) g.drawImage(poster, 0, 0)

	const type = ["video/mp4;codecs=avc1.640028", "video/webm;codecs=vp9"].find((m) => MediaRecorder.isTypeSupported(m))
	const recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: bits })
	const chunks = []
	recorder.ondataavailable = (e) => chunks.push(e.data)
	const stopped = new Promise((done) => (recorder.onstop = done))
	recorder.start()
	if (poster) await new Promise((done) => setTimeout(done, 50))
	const start = performance.now()
	await new Promise((done) => {
		const tick = () => {
			const t = performance.now() - start
			render(timesAt(Math.min(t, duration)))
			if (t < duration) requestAnimationFrame(tick)
			else done()
		}
		tick()
	})
	recorder.stop()
	await stopped
	return encode(new Blob(chunks), type)
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
