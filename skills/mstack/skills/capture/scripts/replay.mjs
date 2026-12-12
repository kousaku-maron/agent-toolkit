#!/usr/bin/env node
// 残っている台本で撮り直す。台本ごとに、撮影、動画か静止画、確かめる画像までを作る。
//   node replay.mjs <出力フォルダ> --url <修正後のURL> [--before-url <修正前のURL>] [台本.mjs ...]
// 台本を省くと、今のフォルダの .agents/capture/*.mjs を全部、名前の順に撮る。
// 台本はアプリのデータを共有することがあるので、1つずつ撮る。
import { spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { readdir } from "node:fs/promises"
import { basename, dirname, join, resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { parseArgs } from "node:util"
import { CaptureError, checkBrowser } from "./browser.mjs"

const FORMS = {
	video: { sides: [undefined], ext: "mp4" }, // 操作の動画
	still: { sides: [undefined], ext: "png" }, // 静止画1枚
	compare: { sides: ["before", "after"], ext: "mp4" }, // 前後を並べた動画
	"compare-still": { sides: ["before", "after"], ext: "png" }, // 前後を並べた静止画
}
const SCENARIO_DIR = join(".agents", "capture")
const HERE = dirname(fileURLToPath(import.meta.url))

async function main() {
	const { values, positionals } = parseArgs({ allowPositionals: true, options: { url: { type: "string" }, "before-url": { type: "string" } } })
	const [outArg, ...given] = positionals
	if (!outArg || !values.url) throw new CaptureError("使い方: node replay.mjs <出力フォルダ> --url <修正後のURL> [--before-url <修正前のURL>] [台本.mjs ...]")
	const out = resolve(outArg)
	if (existsSync(out) && (await readdir(out)).length) throw new CaptureError(`${out} が空でない。新しいフォルダを指定する`)
	const files = given.length ? given : await savedScenarios()
	if (!files.length) throw new CaptureError(`台本がない。${resolve(SCENARIO_DIR)} に台本を書くか、台本のファイルを渡す`)

	const scenarios = []
	const problems = []
	for (const file of files) {
		try {
			scenarios.push(await load(file, values["before-url"]))
		} catch (e) {
			problems.push(`  ${file}: ${e.message}`)
		}
	}
	if (problems.length) throw new CaptureError(`台本を直す:\n${problems.join("\n")}`)
	await checkBrowser()

	const urls = { before: values["before-url"], after: values.url }
	const results = []
	for (const scenario of scenarios) results.push(await replay(scenario, out, urls))
	console.log("\n結果:")
	for (const r of results) console.log(r.error ? `FAIL  ${r.name}  ${r.seconds}秒  ${r.error}` : `ok    ${r.name}  ${r.seconds}秒  ${r.files.join(" ")}`)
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
		throw new Error(`読み込めない: ${e.message.split("\n")[0]}`)
	}
	if (!Object.hasOwn(FORMS, scenario?.form)) throw new Error(`form を ${Object.keys(FORMS).join("、")} のどれかにする（今は ${scenario?.form}）`)
	const form = FORMS[scenario.form]
	if (form.sides.includes("before") && !beforeUrl) throw new Error(`form が ${scenario.form} なので、--before-url に修正前の URL を渡す`)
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
		// ブラウザが H.264 を書き出せないと、render.mjs は .webm にする。
		const video = [".mp4", ".webm"].map((ext) => join(out, name + ext)).find(existsSync)
		await run("still.mjs", [video, "all", join(out, `${name}-check.png`)])
		const sheets = (await readdir(out)).filter((f) => f.startsWith(`${name}-check-`) && f.endsWith(".png")).map((f) => join(out, f))
		return { name, seconds: seconds(), files: [video, ...sheets] }
	} catch (e) {
		return { name, seconds: seconds(), error: e.message }
	}
}

// 子の出力はそのまま見せる。止まったら、エラーの最初の行を返す。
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
			fail(new Error(line ?? `${script} が止まった（終了コード ${code ?? "なし"}）`))
		})
	})
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
