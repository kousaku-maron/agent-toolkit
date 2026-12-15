#!/usr/bin/env node
// Prototype: write a capture scenario by driving a live browser one step at a time, then save the steps that worked as the scenario.
// Each step runs at once on the open page and prints the page's accessibility tree, so you see the result before writing the next step.
//   node live.mjs start <state folder> --url <URL> [--viewport 1280x720]   shows the page at URL: prints the tree and a screenshot path
//   node live.mjs open <state folder> '<code>'      code for the scenario's open(), from a blank page: go to url, log in, reach the starting screen
//   node live.mjs run <state folder> '<code>' [--shot]   one scene of run(): say(...) then its actions. Gets page and every run tool
//   node live.mjs look <state folder> [--shot]      prints the tree again
//   node live.mjs reset <state folder>              replays the kept steps from a blank page, after a step failed halfway; undo also drops the last kept step
//   node live.mjs save <state folder> <scenario.mjs> --form video --about "<line 1>" [--mask "#a,#b"]   writes the scenario and stops
//   node live.mjs stop <state folder>
// A failed step is not kept. Each step is its own scope, so declare the locators a step needs inside it (save declares a repeated one once).
// Tools act at once in the live page: wait() and cover() do nothing, say() only records, zoom() and frame() check that the element is visible.
import { spawn } from "node:child_process"
import { existsSync, rmSync } from "node:fs"
import { mkdir, writeFile } from "node:fs/promises"
import { request, createServer } from "node:http"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { parseArgs } from "node:util"

const BROWSER = resolve(fileURLToPath(import.meta.url), "../../../skills/capture/scripts/browser.mjs")
const TREE_CHARS = 4000
const STEP_MS = 15000
const AsyncFunction = (async () => {}).constructor
const TOOLS = ["say", "zoom", "zoomOut", "frame", "click", "type", "hover", "key", "fast", "cover", "wait"]

const { values, positionals } = parseArgs({
	allowPositionals: true,
	options: { url: { type: "string" }, viewport: { type: "string" }, shot: { type: "boolean" }, form: { type: "string" }, about: { type: "string" }, mask: { type: "string" } },
})
const [command, stateArg, ...rest] = positionals
if (!command || !stateArg) usage()
const state = resolve(stateArg)
const socket = join(state, "live.sock")

if (command === "serve") await serve()
else if (command === "start") await start()
else if (["open", "run", "look", "reset", "undo", "save", "stop"].includes(command)) await call(command)
else usage()

function usage() {
	console.error("usage: node live.mjs start|open|run|look|reset|save|stop <state folder> ... (see the top of live.mjs)")
	process.exit(2)
}

async function start() {
	if (!values.url) usage()
	await mkdir(state, { recursive: true })
	if (existsSync(socket)) throw new Error(`${socket} exists. Stop the old session or use a new folder`)
	const args = [fileURLToPath(import.meta.url), "serve", state, "--url", values.url, ...(values.viewport ? ["--viewport", values.viewport] : [])]
	const child = spawn(process.execPath, args, { detached: true, stdio: "ignore" })
	child.unref()
	for (let i = 0; i < 300 && !existsSync(socket); i++) await new Promise((r) => setTimeout(r, 50))
	if (!existsSync(socket)) throw new Error("the live browser did not start")
	await call("look", { shot: true })
}

async function call(name, extra = {}) {
	const body = JSON.stringify({ name, code: rest[0], file: rest[0], form: values.form, about: values.about, mask: values.mask, shot: values.shot, ...extra })
	const reply = await new Promise((done, fail) => {
		const req = request({ socketPath: socket, method: "POST", path: "/" }, (res) => {
			let text = ""
			res.on("data", (c) => (text += c))
			res.on("end", () => done(JSON.parse(text)))
		})
		req.on("error", (e) => fail(new Error(`no live session in ${state}: ${e.message}`)))
		req.end(body)
	})
	console.log(reply.text)
	if (!reply.ok) process.exitCode = 1
}

async function serve() {
	const { launch } = await import(BROWSER)
	const [width, height] = (values.viewport ?? "1280x720").split("x").map(Number)
	const browser = await launch()
	const page = await browser.newPage({ viewport: { width, height }, locale: "ja-JP" })
	const url = values.url
	const kept = { open: [], run: [] }
	let shots = 0
	await page.goto(url)

	// The same placement rules shoot.mjs stops on, checked here so a step that would fail the real capture fails now.
	const whole = { x: 0, y: 0, width, height }
	let crop = whole
	let framed
	const box = async (locator) => {
		await locator.waitFor({ state: "visible", timeout: 5000 })
		await locator.scrollIntoViewIfNeeded()
		const b = await locator.boundingBox()
		if (!b) throw new Error(`the element is not on screen: ${locator}`)
		return b
	}
	const inCrop = (r, locator) => {
		const inside = r.x >= crop.x - 2 && r.y >= crop.y - 2 && r.x + r.width <= crop.x + crop.width + 2 && r.y + r.height <= crop.y + crop.height + 2
		if (!inside) throw new Error(`the element is outside the zoomed region: ${locator}. Call zoomOut() first, or zoom to that element`)
	}
	const point = async (locator) => {
		const r = await box(locator)
		inCrop({ x: r.x + r.width * 0.86, y: r.y + r.height * 0.8, width: 0, height: 0 }, locator)
	}
	const checkFrame = async () => {
		if (!framed) return
		const now = await framed.locator.boundingBox().catch(() => null)
		if (!now || ["x", "y", "width", "height"].some((k) => Math.abs(now[k] - framed.rect[k]) > 2)) throw new Error(`the framed element moved or disappeared after it was framed: ${framed.locator}. Call frame(null) before an action that moves it`)
	}
	const act = (fn) => async (...args) => {
		await checkFrame()
		const result = await fn(...args)
		await checkFrame()
		return result
	}
	page.on("domcontentloaded", () => {
		if (crop !== whole) navigatedZoomed = true
	})
	let navigatedZoomed = false
	const tools = {
		say: async () => {},
		zoom: act(async (locator, scale = 2) => {
			const r = await box(locator)
			const fit = Math.min(scale, (width * 0.95) / r.width, (height * 0.95) / r.height)
			const w = width / Math.max(1, fit)
			const h = height / Math.max(1, fit)
			const clamp = (v, max) => Math.max(0, Math.min(max, v))
			crop = { x: clamp(r.x + r.width / 2 - w / 2, width - w), y: clamp(r.y + r.height / 2 - h / 2, height - h), width: w, height: h }
		}),
		zoomOut: act(async () => {
			crop = whole
		}),
		frame: act(async (locator) => {
			if (!locator) return void (framed = undefined)
			const rect = await box(locator)
			inCrop(rect, locator)
			framed = { locator, rect }
		}),
		click: act(async (locator) => {
			await point(locator)
			await locator.click()
		}),
		type: act(async (locator, text) => {
			await point(locator)
			await locator.fill("")
			await locator.pressSequentially(text)
		}),
		hover: act(async (locator) => {
			await point(locator)
			await locator.hover()
		}),
		key: act((keys) => page.keyboard.press(keys)),
		fast: (wait) => wait(),
		cover: async () => {},
		wait: act(async () => {}),
	}
	const resetView = () => {
		crop = whole
		framed = undefined
		navigatedZoomed = false
	}
	const exec = (kind, code) => {
		const fn = kind === "open" ? new AsyncFunction("page", "url", "side", code) : new AsyncFunction("page", "side", ...TOOLS, code)
		const run = kind === "open" ? fn(page, url, undefined) : fn(page, undefined, ...TOOLS.map((t) => tools[t]))
		return Promise.race([run, new Promise((_, fail) => setTimeout(() => fail(new Error(`the step took over ${STEP_MS / 1000}s`)), STEP_MS))])
	}
	const look = async (shot) => {
		let tree = await page.locator("body").ariaSnapshot()
		if (tree.length > TREE_CHARS) tree = `${tree.slice(0, TREE_CHARS)}\n... (cut at ${TREE_CHARS} characters)`
		let text = `url: ${page.url()}\n${tree}`
		if (shot) {
			const file = join(state, `shot-${++shots}.png`)
			await page.screenshot({ path: file })
			text += `\nscreenshot: ${file}`
		}
		return text
	}

	const handlers = {
		look: async ({ shot }) => ({ ok: true, text: await look(shot) }),
		open: (req) => step("open", req),
		run: (req) => step("run", req),
		reset: async () => ({ ok: true, text: await replayKept() }),
		undo: async () => {
			const kind = kept.run.length ? "run" : "open"
			const dropped = kept[kind].pop()
			if (!dropped) return { ok: false, text: "no kept steps" }
			return { ok: true, text: `dropped the last ${kind} step\n${await replayKept()}` }
		},
		save: async ({ file, form, about, mask }) => {
			if (!file || !form || !about) return { ok: false, text: 'save needs <scenario.mjs> --form <form> --about "<line 1>"' }
			const source = scenario({ form, about, mask: mask ? mask.split(",").map((s) => s.trim()) : [], kept, viewport: { width, height } })
			await mkdir(dirname(resolve(file)), { recursive: true })
			await writeFile(resolve(file), source)
			await import(`${pathToFileURL(resolve(file))}?${Date.now()}`)
			setTimeout(stop, 50)
			return { ok: true, text: `Saved: ${resolve(file)} (${kept.open.length} open steps, ${kept.run.length} scenes). The live browser stopped` }
		},
		stop: async () => {
			setTimeout(stop, 50)
			return { ok: true, text: "stopped" }
		},
	}
	// The real capture starts each open() on a blank page, so the kept steps start there too.
	async function replayKept() {
		resetView()
		await page.goto("about:blank")
		for (const kind of ["open", "run"]) for (const code of kept[kind]) await exec(kind, code)
		return `replayed ${kept.open.length + kept.run.length} kept steps\n${await look(false)}`
	}
	async function step(kind, { code, shot }) {
		if (!code) return { ok: false, text: `${kind} needs code` }
		// A tool called without await overlaps the next one, and the real capture then fails with "browser has been closed".
		const unawaited = code.split("\n").find((l) => new RegExp(`^\\s*(${TOOLS.join("|")})\\(`).test(l))
		if (unawaited) return { ok: false, text: `error, step not kept: add await before ${unawaited.trim()}` }
		if (kind === "open" && !kept.open.length) {
			resetView()
			await page.goto("about:blank")
		}
		const before = { crop, framed }
		try {
			await exec(kind, code)
			if (navigatedZoomed) throw new Error("the page navigated while zoomed in. Call zoomOut() before an action that navigates")
		} catch (e) {
			;({ crop, framed } = before)
			navigatedZoomed = false
			return { ok: false, text: `error, step not kept: ${e.message.split("\n").slice(0, 3).join(" ")}\nThe page may be halfway through the step. Run reset to go back to the kept steps.\n${await look(shot)}` }
		}
		kept[kind].push(code.trim())
		return { ok: true, text: `ok, kept as ${kind} step ${kept[kind].length}\n${await look(shot)}` }
	}

	const server = createServer((req, res) => {
		let body = ""
		req.on("data", (c) => (body += c))
		req.on("end", async () => {
			const input = JSON.parse(body)
			const handler = handlers[input.name]
			const reply = handler ? await handler(input).catch((e) => ({ ok: false, text: `error: ${e.message}` })) : { ok: false, text: `unknown command ${input.name}` }
			res.end(JSON.stringify(reply))
		})
	})
	async function stop() {
		server.close()
		await browser.close()
		process.exit(0)
	}
	server.listen(socket)
	process.on("exit", () => rmSync(socket, { force: true }))
}

function scenario({ form, about, mask, kept, viewport }) {
	const indent = (code) => {
		const lines = code.split("\n")
		const cut = Math.min(...lines.filter((l) => l.trim()).map((l) => l.match(/^\s*/)[0].length))
		return lines.map((l) => (l.trim() ? `\t\t${l.slice(cut)}` : "")).join("\n")
	}
	const block = (code) => `\t\t{\n${indent(code).replace(/^/gm, "\t")}\n\t\t}`
	// Steps run in their own scopes. When every step that declares a name declares it the same way, declare it once at the top
	// and join the steps without braces, as a hand-written scenario reads.
	const DECLARE = /^\s*const (\w+) = (.+)$/
	const declared = new Map()
	for (const line of kept.run.flatMap((code) => code.split("\n"))) {
		const [, name, value] = line.match(DECLARE) ?? []
		if (name) declared.set(name, (declared.get(name) ?? new Set()).add(value.trim()))
	}
	const flat = [...declared.values()].every((values) => values.size === 1)
	const hoisted = [...declared].map(([name, values]) => `const ${name} = ${[...values][0]}`)
	const body = flat
		? [hoisted.join("\n"), ...kept.run.map((code) => code.split("\n").filter((l) => !DECLARE.test(l)).join("\n"))].filter((c) => c.trim()).map(indent).join("\n\n")
		: kept.run.map(block).join("\n\n")
	const used = TOOLS.filter((t) => kept.run.some((code) => new RegExp(`\\b${t}\\(`).test(code)))
	const size = viewport.width === 1280 && viewport.height === 720 ? "" : `\tviewport: ${JSON.stringify(viewport)},\n`
	return `// ${about}
export default {
	form: ${JSON.stringify(form)},
${size}${mask.length ? `\tmask: ${JSON.stringify(mask)},\n` : ""}	async open({ page, url }) {
${kept.open.map(indent).join("\n")}
	},
	async run({ ${["page", ...used].join(", ")} }) {
${body}
	},
}
`
}
