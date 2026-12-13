#!/usr/bin/env node
// Recaptures with saved scenarios. For each scenario, makes the take, the video or still, and the check images.
//   node replay.mjs <output folder> --url <after URL> [--before-url <before URL>] [scenario.mjs ...]
// Without scenarios, captures every .agents/capture/*.mjs in the current folder, in name order.
// Scenarios can share the app's data, so they are captured one at a time.
import { spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { readdir } from "node:fs/promises"
import { basename, dirname, join, resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { parseArgs } from "node:util"
import { CaptureError, checkBrowser } from "./browser.mjs"

const FORMS = {
	video: { sides: [undefined], ext: "mp4" }, // a video of the actions
	still: { sides: [undefined], ext: "png" }, // one still image
	compare: { sides: ["before", "after"], ext: "mp4" }, // before and after videos side by side
	"compare-still": { sides: ["before", "after"], ext: "png" }, // before and after stills side by side
}
const SCENARIO_DIR = join(".agents", "capture")
const HERE = dirname(fileURLToPath(import.meta.url))

async function main() {
	const { values, positionals } = parseArgs({ allowPositionals: true, options: { url: { type: "string" }, "before-url": { type: "string" } } })
	const [outArg, ...given] = positionals
	if (!outArg || !values.url) throw new CaptureError("usage: node replay.mjs <output folder> --url <after URL> [--before-url <before URL>] [scenario.mjs ...]")
	const out = resolve(outArg)
	if (existsSync(out) && (await readdir(out)).length) throw new CaptureError(`${out} is not empty. Give a new folder`)
	const files = given.length ? given : await savedScenarios()
	if (!files.length) throw new CaptureError(`no scenarios. Write one in ${resolve(SCENARIO_DIR)} or pass scenario files`)

	const scenarios = []
	const problems = []
	for (const file of files) {
		try {
			scenarios.push(await load(file, values["before-url"]))
		} catch (e) {
			problems.push(`  ${file}: ${e.message}`)
		}
	}
	if (problems.length) throw new CaptureError(`fix the scenarios:\n${problems.join("\n")}`)
	await checkBrowser()

	const urls = { before: values["before-url"], after: values.url }
	const results = []
	for (const scenario of scenarios) results.push(await replay(scenario, out, urls))
	console.log("\nResults:")
	for (const r of results) console.log(r.error ? `FAIL  ${r.name}  ${r.seconds}s  ${r.error}` : `ok    ${r.name}  ${r.seconds}s  ${r.files.join(" ")}`)
	if (results.some((r) => r.error)) process.exitCode = 1
}

async function savedScenarios() {
	if (!existsSync(SCENARIO_DIR)) return []
	return (await readdir(SCENARIO_DIR))
		.filter((f) => f.endsWith(".mjs"))
		.sort()
		.map((f) => join(SCENARIO_DIR, f))
}

async function load(file, beforeUrl) {
	let scenario
	try {
		scenario = (await import(pathToFileURL(resolve(file)))).default
	} catch (e) {
		throw new Error(`cannot load: ${e.message.split("\n")[0]}`)
	}
	if (!Object.hasOwn(FORMS, scenario?.form)) throw new Error(`form must be one of ${Object.keys(FORMS).join(", ")} (now ${scenario?.form})`)
	const form = FORMS[scenario.form]
	if (form.sides.includes("before") && !beforeUrl) throw new Error(`form is ${scenario.form}, so pass the before URL as --before-url`)
	return { file: resolve(file), name: basename(file, ".mjs"), form }
}

async function replay({ file, name, form }, out, urls) {
	console.log(`\n== ${name}`)
	const started = Date.now()
	const seconds = () => ((Date.now() - started) / 1000).toFixed(1)
	try {
		const dirs = []
		for (const side of form.sides) {
			const dir = join(out, name, side ?? "take")
			await run("shoot.mjs", [file, dir, "--url", urls[side ?? "after"], ...(side ? ["--side", side] : [])])
			dirs.push(dir)
		}
		await run("render.mjs", [join(out, `${name}.${form.ext}`), ...dirs])
		if (form.ext === "png") return { name, seconds: seconds(), files: [join(out, `${name}.png`)] }
		// When the browser cannot write H.264, render.mjs makes a .webm.
		const video = [".mp4", ".webm"].map((ext) => join(out, name + ext)).find(existsSync)
		await run("still.mjs", [video, "all", join(out, `${name}-check.png`)])
		const sheets = (await readdir(out)).filter((f) => f.startsWith(`${name}-check-`) && f.endsWith(".png")).map((f) => join(out, f))
		return { name, seconds: seconds(), files: [video, ...sheets] }
	} catch (e) {
		return { name, seconds: seconds(), error: e.message }
	}
}

function run(script, args) {
	return new Promise((done, fail) => {
		const child = spawn(process.execPath, [join(HERE, script), ...args], { stdio: ["ignore", "inherit", "pipe"] })
		let stderr = ""
		child.stderr.on("data", (chunk) => {
			process.stderr.write(chunk)
			stderr += chunk
		})
		child.on("error", fail)
		child.on("close", (code) => {
			if (code === 0) return done()
			const line = stderr.split("\n").find((l) => l.trim())
			fail(new Error(line ?? `${script} stopped (exit code ${code ?? "none"})`))
		})
	})
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
