#!/usr/bin/env node
// Times each stage replay.mjs runs, for one scenario, several times. Runs the same scripts in the same order as replay.mjs,
// plus a browser start and close on its own, so the stages add up to one replay.
//   node bench-replay.mjs <runs> <scenario.mjs> --url <URL>
// Prints one TSV row per stage per run, then the median and range of each stage. Writes captures to a new mktemp folder.
import { spawnSync } from "node:child_process"
import { mkdtempSync, readFileSync, readdirSync } from "node:fs"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { parseArgs } from "node:util"

const SCRIPTS = resolve(dirname(fileURLToPath(import.meta.url)), "../../skills/capture/scripts")
const { values, positionals } = parseArgs({ allowPositionals: true, options: { url: { type: "string" } } })
const [runs, scenario] = positionals
if (!Number(runs) || !scenario || !values.url) throw new Error("usage: node bench-replay.mjs <runs> <scenario.mjs> --url <URL>")

const node = (script, args) => {
	const t = performance.now()
	const r = spawnSync(process.execPath, [join(SCRIPTS, script), ...args], { encoding: "utf8" })
	if (r.status !== 0) throw new Error(`${script} failed: ${r.stderr}`)
	return { ms: performance.now() - t, out: r.stdout }
}

const rows = []
const root = mkdtempSync("/var/tmp/capture-bench.")
for (let i = 0; i < Number(runs); i++) {
	const out = join(root, String(i))
	const take = join(out, "take")
	const launch = node("preflight.mjs", [])
	const shoot = node("shoot.mjs", [scenario, take, "--url", values.url])
	const video = JSON.parse(readFileSync(join(take, "take.json"), "utf8")).duration
	const render = node("render.mjs", [join(out, "v.mp4"), take])
	const file = readdirSync(out).find((f) => /^v\.(mp4|webm)$/.test(f))
	const still = node("still.mjs", [join(out, file), "all", join(out, "v-check.png")])
	const replay = node("replay.mjs", [join(out, "replay"), "--url", values.url, scenario])
	if (!/^ok /m.test(replay.out)) throw new Error(`replay did not print ok:\n${replay.out}`)
	const sheets = readdirSync(out).filter((f) => f.startsWith("v-check-")).length
	const run = { "browser start+close": launch.ms, "shoot (whole)": shoot.ms, "  take length (video)": video, "  shoot minus take": shoot.ms - video, "render": render.ms, "still (check sheets)": still.ms, "sum of stages": shoot.ms + render.ms + still.ms, "replay.mjs (whole)": replay.ms }
	for (const [stage, ms] of Object.entries(run)) rows.push({ run: i, stage, ms })
	console.log(`run ${i}: ${sheets} check sheets, ${Object.entries(run).map(([k, v]) => `${k.trim()} ${(v / 1000).toFixed(1)}s`).join(", ")}`)
}
console.log(`\nstage\tmedian s\tmin s\tmax s\truns\t(captures in ${root})`)
for (const stage of [...new Set(rows.map((r) => r.stage))]) {
	const ms = rows.filter((r) => r.stage === stage).map((r) => r.ms).sort((a, b) => a - b)
	const median = ms.length % 2 ? ms[(ms.length - 1) / 2] : (ms[ms.length / 2 - 1] + ms[ms.length / 2]) / 2
	console.log(`${stage}\t${(median / 1000).toFixed(1)}\t${(ms[0] / 1000).toFixed(1)}\t${(ms.at(-1) / 1000).toFixed(1)}\t${ms.length}`)
}
