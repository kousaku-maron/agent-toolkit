#!/usr/bin/env node
// 台本を1回動かし、画面のコマと、字幕・拡大・カーソルの記録を <撮影フォルダ> に残す。
// ページには何も書き足さない。見た目は render.mjs が後から付ける。
//   node shoot.mjs <台本.mjs> <撮影フォルダ> --url <URL> [--side before|after]
import { mkdir, readdir, writeFile } from "node:fs/promises"
import { join, resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { parseArgs } from "node:util"
import { CaptureError, launch } from "./browser.mjs"

const SCALE = 2
const ZOOM_MS = 700
const MOVE_MS = 500

async function main() {
	const { values, positionals } = parseArgs({ allowPositionals: true, options: { url: { type: "string" }, side: { type: "string" } } })
	const [scenarioPath, dir] = positionals
	if (!scenarioPath || !dir || !values.url || ![undefined, "before", "after"].includes(values.side)) {
		throw new CaptureError("使い方: node shoot.mjs <台本.mjs> <撮影フォルダ> --url <URL> [--side before|after]")
	}
	await mkdir(dir, { recursive: true })
	if ((await readdir(dir)).length) throw new CaptureError(`${dir} が空でない。新しいフォルダを指定する`)
	const scenario = (await import(pathToFileURL(resolve(scenarioPath)))).default
	const viewport = scenario.viewport ?? { width: 1280, height: 720 }

	// headless の screencast は、起動時の倍率で撮る。deviceScaleFactor だけでは等倍のコマになる。
	const browser = await launch([`--force-device-scale-factor=${SCALE}`])
	try {
		const context = await browser.newContext({ viewport, deviceScaleFactor: SCALE, locale: "ja-JP" })
		const page = await context.newPage()
		await scenario.open({ page, url: values.url, side: values.side })
		checkViewport(page, viewport)
		const take = await record(page, viewport, dir, (tools) => scenario.run({ page, side: values.side, ...tools }))
		checkViewport(page, viewport)
		await writeFile(join(dir, "take.json"), JSON.stringify({ side: values.side, viewport, ...take }, null, 1))
		console.log(`撮影した: ${dir} (${(take.duration / 1000).toFixed(1)}秒, ${take.frames.length}コマ)`)
	} finally {
		await browser.close()
	}
}

async function record(page, viewport, dir, run) {
	const frames = []
	const writes = []
	const events = []
	const whole = { x: 0, y: 0, width: viewport.width, height: viewport.height }
	let crop = whole // 動画に今映っている範囲
	let framed
	let left = false // 拡大したまま、別のページに移った
	page.on("domcontentloaded", () => (left ||= crop !== whole))
	await page.screencast.start({
		size: { width: viewport.width * SCALE, height: viewport.height * SCALE },
		quality: 90,
		onFrame: ({ data, timestamp }) => {
			const file = `${String(frames.length).padStart(5, "0")}.jpg`
			frames.push({ t: timestamp, file })
			writes.push(writeFile(join(dir, file), data))
		},
	})
	while (!frames.length) await page.waitForTimeout(20)
	const t0 = Date.now()
	const log = (type, data) => events.push({ t: Date.now() - t0, type, ...data })

	// 記録した位置と実物がずれたまま進むと、違う場所を見せる動画になるので止める。
	const checkFrame = async () => {
		if (left) throw new CaptureError("拡大したままページが移った。移る操作の前に zoomOut() で戻す")
		if (!framed) return
		const now = await visibleBox(framed.locator)
		if (!now || moved(now, framed.rect)) throw new CaptureError(`赤枠を付けた要素が、枠を付けた後に動いたか消えた: ${framed.locator}。動かす操作の前に frame(null) で外す`)
	}
	const step = (fn) => async (...args) => {
		await checkFrame()
		const result = await fn(...args)
		await checkFrame()
		return result
	}
	const locate = async (locator) => {
		await locator.scrollIntoViewIfNeeded()
		return settledBox(page, locator)
	}
	const checkInCrop = (rect, locator) => {
		const inside = rect.x >= crop.x - 2 && rect.y >= crop.y - 2 && rect.x + rect.width <= crop.x + crop.width + 2 && rect.y + rect.height <= crop.y + crop.height + 2
		if (!inside) throw new CaptureError(`要素が、拡大して映している範囲の外にある: ${locator}。先に zoomOut() で戻すか、その要素へ zoom する`)
	}
	const pointAt = async (locator) => {
		// 文字にカーソルが重ならないよう、右下寄りを指す。
		const rect = await locate(locator)
		const point = { x: rect.x + rect.width * 0.86, y: rect.y + rect.height * 0.8, width: 0, height: 0 }
		checkInCrop(point, locator)
		const position = { x: point.x - rect.left, y: point.y - rect.top }
		if (await locator.evaluate(hitsInnerControl, position)) throw new CaptureError(`指す位置に、別のボタンやリンクがある: ${locator}。押したい部品そのものを指定する`)
		log("move", { x: point.x, y: point.y, ms: MOVE_MS })
		await locator.hover({ position })
		await page.waitForTimeout(MOVE_MS)
		const now = await visibleBox(locator)
		if (!now || moved(now, rect, 10)) throw new CaptureError(`カーソルを動かしている間に要素が動いた: ${locator}。動きが終わるのを待つ`)
		return position
	}

	await run({
		say: step(async (text) => log("say", { text })),
		zoom: step(async (locator, scale = SCALE) => {
			const rect = await locate(locator)
			// 大きい要素は、端が切れない倍率に下げる。
			const fit = Math.min(scale, (viewport.width * 0.95) / rect.width, (viewport.height * 0.95) / rect.height)
			const width = viewport.width / Math.max(1, fit)
			const height = viewport.height / Math.max(1, fit)
			const clamp = (v, max) => Math.max(0, Math.min(max, v))
			crop = { x: clamp(rect.x + rect.width / 2 - width / 2, viewport.width - width), y: clamp(rect.y + rect.height / 2 - height / 2, viewport.height - height), width, height }
			log("zoom", { crop, ms: ZOOM_MS })
			await page.waitForTimeout(ZOOM_MS)
			const now = await visibleBox(locator)
			if (!now || moved(now, rect)) throw new CaptureError(`拡大している間に要素が動いた: ${locator}。動きが終わるのを待ってから zoom する`)
		}),
		zoomOut: step(async () => {
			crop = whole
			log("zoom", { crop, ms: ZOOM_MS })
			await page.waitForTimeout(ZOOM_MS)
		}),
		frame: step(async (locator) => {
			const rect = locator && (await locate(locator))
			if (rect) checkInCrop(rect, locator)
			framed = locator && { locator, rect }
			log("frame", { rect })
		}),
		hover: step(pointAt),
		click: step(async (locator) => {
			const position = await pointAt(locator)
			log("press")
			await page.waitForTimeout(200) // 押した部品が消える前に、赤い丸を見せる
			await locator.click({ position })
		}),
		type: step(async (locator, text) => {
			await pointAt(locator)
			await locator.fill("")
			await locator.pressSequentially(text, { delay: 60 })
		}),
		wait: step(async (ms) => {
			const end = Date.now() + ms
			while (Date.now() < end) {
				await page.waitForTimeout(Math.max(0, Math.min(200, end - Date.now())))
				await checkFrame()
			}
		}),
	})
	await checkFrame()
	const duration = Date.now() - t0
	await page.screencast.stop()
	await Promise.all(writes)
	if (!events.some((e) => e.type === "say")) throw new CaptureError("台本に say がない。字幕を1つ以上付ける")
	return { duration, frames: frames.map((f) => ({ ...f, t: Math.max(0, f.t - t0) })), events }
}

function checkViewport(page, viewport) {
	const now = page.viewportSize()
	if (now.width !== viewport.width || now.height !== viewport.height) throw new CaptureError("画面の大きさが途中で変わった。大きさは setViewportSize でなく、台本の viewport に書く")
}

const moved = (a, b, limit = 2) => ["x", "y", "width", "height"].some((k) => Math.abs(a[k] - b[k]) > limit)

// 要素のうち、画面に見えている部分。スクロール領域などで隠れた部分は除く。left と top は要素全体の左上。
// boundingBox() は、別サイトの iframe の枠線と余白の分だけずれるので使わない。
async function visibleBox(locator) {
	if (!(await locator.count())) return null
	try {
		const element = await locator.elementHandle({ timeout: 1000 })
		const { all, seen } = await element.evaluate(
			(el) =>
				new Promise((done) => {
					const observer = new IntersectionObserver(([e]) => {
						observer.disconnect()
						done({ all: e.boundingClientRect.toJSON(), seen: e.intersectionRect.toJSON() })
					})
					observer.observe(el)
				}),
		)
		if (!seen.width || !seen.height) return null
		const origin = { x: 0, y: 0 }
		for (let frame = await element.ownerFrame(); frame?.parentFrame(); frame = frame.parentFrame()) {
			const inner = await (await frame.frameElement()).evaluate((el) => {
				const box = el.getBoundingClientRect()
				const style = getComputedStyle(el)
				return { x: box.x + el.clientLeft + parseFloat(style.paddingLeft), y: box.y + el.clientTop + parseFloat(style.paddingTop) }
			})
			origin.x += inner.x
			origin.y += inner.y
		}
		return { x: origin.x + seen.x, y: origin.y + seen.y, width: seen.width, height: seen.height, left: origin.x + all.x, top: origin.y + all.y }
	} catch (e) {
		// 調べている間に要素が消えたときも、見えないものとして扱う。
		if (e.name === "TimeoutError" || /not attached|detached|context was destroyed/i.test(e.message)) return null
		throw e
	}
}

// ブラウザの中で動く。
function hitsInnerControl(el, { x, y }) {
	const box = el.getBoundingClientRect()
	const control = el.getRootNode().elementFromPoint(box.x + x, box.y + y)?.closest("a, button, input, select, textarea, [role=button], [role=link]")
	return Boolean(control && control !== el && el.contains(control))
}

async function settledBox(page, locator) {
	let last = await visibleBox(locator)
	for (let i = 0; i < 50; i++) {
		await page.waitForTimeout(100)
		const now = await visibleBox(locator)
		if (last && now && !moved(last, now)) return now
		last = now
	}
	throw new CaptureError(`要素が画面に見えないか、動き続けている: ${locator}`)
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
