#!/usr/bin/env node
// Runs a scenario once and leaves the screen frames and a record of captions, zooms, and the cursor in <capture folder>.
// render.mjs adds the visuals later. The only thing written into the page is the mask that hides personal information.
//   node shoot.mjs <scenario.mjs> <capture folder> --url <URL> [--side before|after] [--dry]
// --dry records nothing and skips the waits that exist only for viewers. It runs the scenario's actions and the waits inside fast,
// stops on the same position checks as a real capture, and saves the first screen as first.png.
import { mkdir, readdir, writeFile } from "node:fs/promises"
import { join, resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { parseArgs } from "node:util"
import { CaptureError, launch } from "./browser.mjs"
import { squeezeWaits, thinFrames } from "./timeline.mjs"

const SCALE = 2
const ZOOM_MS = 700
const MOVE_MS = 500
const PAINT_MS = 200 // how long a screen change takes to reach the frames

async function main() {
	const { values, positionals } = parseArgs({ allowPositionals: true, options: { url: { type: "string" }, side: { type: "string" }, dry: { type: "boolean" } } })
	const [scenarioPath, dir] = positionals
	if (!scenarioPath || !dir || !values.url || ![undefined, "before", "after"].includes(values.side)) {
		throw new CaptureError("usage: node shoot.mjs <scenario.mjs> <capture folder> --url <URL> [--side before|after] [--dry]")
	}
	await mkdir(dir, { recursive: true })
	if ((await readdir(dir)).length) throw new CaptureError(`${dir} is not empty. Give a new folder`)
	const scenario = (await import(pathToFileURL(resolve(scenarioPath)))).default
	const viewport = scenario.viewport ?? { width: 1280, height: 720 }

	// The headless screencast captures at the launch scale. deviceScaleFactor alone gives 1x frames.
	const browser = await launch([`--force-device-scale-factor=${SCALE}`])
	try {
		const context = await browser.newContext({ viewport, deviceScaleFactor: SCALE, locale: "ja-JP" })
		const mask = scenario.mask ?? []
		if (mask.length) await context.addInitScript(hideParts, mask)
		const page = await context.newPage()
		await scenario.open({ page, url: values.url, side: values.side })
		checkViewport(page, viewport)
		const masked = new Set()
		const watch = async () => {
			for (const part of await maskedParts(page, mask)) masked.add(part)
		}
		await watch()
		const first = resolve(dir, "first.png")
		if (values.dry) await page.screenshot({ path: first })
		const take = await record(page, viewport, dir, watch, (tools) => scenario.run({ page, side: values.side, ...tools }), values.dry)
		checkViewport(page, viewport)
		const missed = mask.filter((part) => !masked.has(part))
		if (missed.length) throw new CaptureError(`mask elements were not found, so they were not hidden: ${missed.join(", ")}`)
		if (values.dry) return console.log(`Dry run passed: ${take.events.filter((e) => e.type === "say").length} captions\nFirst screen: ${first}`)
		await writeFile(join(dir, "take.json"), JSON.stringify({ side: values.side, viewport, ...take }, null, 1))
		console.log(`Captured: ${dir} (${(take.duration / 1000).toFixed(1)}s, ${take.frames.length} frames)`)
	} finally {
		await browser.close()
	}
}

async function record(page, viewport, dir, watch, run, dry) {
	const frames = []
	const writes = []
	const events = []
	const waits = []
	let waiting = false // inside fast
	const whole = { x: 0, y: 0, width: viewport.width, height: viewport.height }
	let crop = whole // the region the video shows now
	let framed
	let left = false // moved to another page while zoomed in
	page.on("domcontentloaded", () => (left ||= crop !== whole))
	// Waits that only give viewers time. A dry run skips them.
	const pause = (ms) => (dry ? undefined : page.waitForTimeout(ms))
	if (!dry) await page.screencast.start({
		size: { width: viewport.width * SCALE, height: viewport.height * SCALE },
		quality: 90,
		onFrame: ({ data, timestamp }) => {
			const file = `${String(frames.length).padStart(5, "0")}.jpg`
			frames.push({ t: timestamp, file })
			writes.push(writeFile(join(dir, file), data))
		},
	})
	while (!dry && !frames.length) await page.waitForTimeout(20)
	const t0 = Date.now()
	const log = (type, data) => events.push({ t: Date.now() - t0, type, ...data })

	// If the recorded position drifts from the real one, the video would show the wrong place, so stop.
	const check = async () => {
		await watch()
		if (left) throw new CaptureError("the page navigated while zoomed in. Call zoomOut() before an action that navigates")
		if (!framed) return
		const now = await visibleBox(framed.locator)
		if (!now || moved(now, framed.rect)) throw new CaptureError(`the framed element moved or disappeared after it was framed: ${framed.locator}. Call frame(null) before an action that moves it`)
	}
	// One step runs at a time. A step called while another runs, still running when run ends, or failed before the next step
	// lacks an await.
	let running
	let failed
	const unawaited = () => {
		const { name, error } = running ? { name: running } : failed
		return new CaptureError(`${name}() was called without await${error ? ` and failed: ${error.message}` : ""}. Put await before every say, zoom, click, and other call`)
	}
	const step = (name, fn) => (...args) => {
		if (waiting) throw new CaptureError("inside fast, only wait. Put actions and captions outside it")
		if (running || failed) throw unawaited()
		running = name
		const done = (async () => {
			await check()
			const result = await fn(...args)
			await check()
			return result
		})().finally(() => (running = undefined))
		// An awaited failure stops run first. An unawaited one would otherwise be lost, or show only as "browser has been closed".
		done.catch((error) => (failed ??= { name, error }))
		return done
	}
	const locate = async (locator) => {
		await locator.scrollIntoViewIfNeeded()
		return settledBox(page, locator)
	}
	const checkInCrop = (rect, locator) => {
		const inside = rect.x >= crop.x - 2 && rect.y >= crop.y - 2 && rect.x + rect.width <= crop.x + crop.width + 2 && rect.y + rect.height <= crop.y + crop.height + 2
		if (!inside) throw new CaptureError(`the element is outside the zoomed region: ${locator}. Call zoomOut() first, or zoom to that element`)
	}
	const pointAt = async (locator) => {
		// Point toward the lower right so the cursor does not cover text.
		const rect = await locate(locator)
		const point = { x: rect.x + rect.width * 0.86, y: rect.y + rect.height * 0.8, width: 0, height: 0 }
		checkInCrop(point, locator)
		const position = { x: point.x - rect.left, y: point.y - rect.top }
		if (await locator.evaluate(hitsInnerControl, position)) throw new CaptureError(`another button or link sits at the pointed spot: ${locator}. Target the exact part you want to press`)
		log("move", { x: point.x, y: point.y, ms: MOVE_MS })
		await locator.hover({ position })
		await pause(MOVE_MS)
		const now = await visibleBox(locator)
		if (!now || moved(now, rect, 10)) throw new CaptureError(`the element moved while the cursor was moving: ${locator}. Wait for the movement to finish`)
		return position
	}

	const tools = {
		say: async (text) => log("say", { text }),
		zoom: async (locator, scale = SCALE) => {
			const rect = await locate(locator)
			// For a large element, lower the scale so its edges are not cut off.
			const fit = Math.min(scale, (viewport.width * 0.95) / rect.width, (viewport.height * 0.95) / rect.height)
			const width = viewport.width / Math.max(1, fit)
			const height = viewport.height / Math.max(1, fit)
			const clamp = (v, max) => Math.max(0, Math.min(max, v))
			crop = { x: clamp(rect.x + rect.width / 2 - width / 2, viewport.width - width), y: clamp(rect.y + rect.height / 2 - height / 2, viewport.height - height), width, height }
			log("zoom", { crop, ms: ZOOM_MS })
			await pause(ZOOM_MS)
			const now = await visibleBox(locator)
			if (!now || moved(now, rect)) throw new CaptureError(`the element moved while zooming: ${locator}. Wait for the movement to finish before zooming`)
		},
		zoomOut: async () => {
			crop = whole
			log("zoom", { crop, ms: ZOOM_MS })
			await pause(ZOOM_MS)
		},
		frame: async (locator) => {
			const rect = locator && (await locate(locator))
			if (rect) checkInCrop(rect, locator)
			framed = locator && { locator, rect }
			log("frame", { rect })
		},
		hover: pointAt,
		key: async (keys) => {
			log("key", { text: keys.replace("ControlOrMeta", "Ctrl").replace("Control", "Ctrl").replace("Meta", "⌘").replaceAll("+", " + ") })
			await pause(200)
			await page.keyboard.press(keys)
		},
		fast: async (wait) => {
			const from = Date.now() - t0
			waiting = true
			const checks = async () => {
				while (waiting) {
					await page.waitForTimeout(200)
					await check()
				}
			}
			await Promise.all([Promise.resolve(wait()).finally(() => (waiting = false)), checks()])
			waits.push({ from, to: Date.now() - t0 })
		},
		cover: async () => {
			await pause(PAINT_MS)
			log("cover")
		},
		click: async (locator) => {
			const position = await pointAt(locator)
			log("press")
			await pause(200) // show the red circle before the pressed part disappears
			await locator.click({ position })
		},
		type: async (locator, text) => {
			await pointAt(locator)
			await locator.fill("")
			await locator.pressSequentially(text, { delay: dry ? 0 : 60 })
		},
		wait: async (ms) => {
			const end = Date.now() + (dry ? 0 : ms)
			while (Date.now() < end) {
				await page.waitForTimeout(Math.max(0, Math.min(200, end - Date.now())))
				await check()
			}
		},
	}
	await run(Object.fromEntries(Object.entries(tools).map(([name, fn]) => [name, step(name, fn)])))
	if (running || failed) throw unawaited()
	await pause(PAINT_MS)
	await check()
	const duration = Date.now() - t0
	if (!dry) await page.screencast.stop()
	await Promise.all(writes)
	if (!events.some((e) => e.type === "say")) throw new CaptureError("the scenario has no say. Add at least one caption")
	const { now, spans } = squeezeWaits(waits)
	return {
		duration: now(duration),
		frames: thinFrames(frames.map((f) => ({ ...f, t: now(Math.max(0, f.t - t0)) }))),
		events: [...events.map((e) => ({ ...e, t: now(e.t) })), ...spans.map((s) => ({ ...s, type: "fast" }))].sort((a, b) => a.t - b.t),
	}
}

// Runs in the browser. Turns hidden elements into gray boxes before the page shows.
function hideParts(parts) {
	const sheet = new CSSStyleSheet()
	for (const part of parts) {
		sheet.insertRule(`:is(${part}) { background: #9aa0a6 !important; color: transparent !important; -webkit-text-fill-color: transparent !important; fill: transparent !important; stroke: transparent !important; text-shadow: none !important; filter: contrast(0) !important }`)
		sheet.insertRule(`:is(${part})::placeholder { color: transparent !important; -webkit-text-fill-color: transparent !important }`)
		sheet.insertRule(`:is(${part}) *, :is(${part})::before, :is(${part})::after { visibility: hidden !important }`)
	}
	document.adoptedStyleSheets.push(sheet)
}

// The mask selectors that are gray boxes on the current screen. Stops when an element exists but is not hidden.
async function maskedParts(page, mask) {
	const found = new Set()
	for (const frame of page.frames()) {
		const states = await frame
			.evaluate((parts) => parts.map((part) => [...document.querySelectorAll(part)].map((el) => getComputedStyle(el).filter === "contrast(0)")), mask)
			.catch((e) => {
				// The page is navigating. The next check looks at the new page.
				if (/detached|context was destroyed/i.test(e.message)) return []
				throw e
			})
		states.forEach((state, i) => {
			if (state.includes(false)) throw new CaptureError(`a mask element is not hidden: ${mask[i]}`)
			if (state.length) found.add(mask[i])
		})
	}
	return found
}

function checkViewport(page, viewport) {
	const now = page.viewportSize()
	if (now.width !== viewport.width || now.height !== viewport.height) throw new CaptureError("the screen size changed mid-capture. Set the size in the scenario's viewport, not with setViewportSize")
}

const moved = (a, b, limit = 2) => ["x", "y", "width", "height"].some((k) => Math.abs(a[k] - b[k]) > limit)

// The part of the element visible on screen, excluding parts hidden by scroll areas and the like. left and top are the whole element's top left.
// boundingBox() is off by a cross-site iframe's border and padding, so it is not used.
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
		// An element that disappears while being checked also counts as not visible.
		if (e.name === "TimeoutError" || /not attached|detached|context was destroyed/i.test(e.message)) return null
		throw e
	}
}

// Runs in the browser.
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
	throw new CaptureError(`the element is not visible on screen or keeps moving: ${locator}`)
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
