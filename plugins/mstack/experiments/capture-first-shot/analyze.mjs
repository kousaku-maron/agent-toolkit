#!/usr/bin/env node
// Splits one agent transcript (Claude Code JSONL) into time per stage: the model's turns, and each kind of tool call.
//   node analyze.mjs <label> <transcript.jsonl> [<label> <transcript.jsonl> ...]
// Time with no tool running counts as model time (thinking, writing, and the round trip). Time with tools running goes to
// the stage of the tool that started first. Prints one TSV row per run and stage, then the counts per run.
import { readFileSync } from "node:fs"

// A shell command that runs no node script and starts by printing files counts as reading. Otherwise the first script it names decides the stage.
const READS = /^\s*(cd [^&;]+(&&|;)\s*)?(cat|sed|head|tail|ls|grep|wc)\b/
const reads = (t) => t.name === "Bash" && READS.test(t.input.command) && !/\bnode\b/.test(t.input.command)
const bash = (pattern) => (t) => t.name === "Bash" && !reads(t) && pattern.test(t.input.command)
const STAGES = [
	["replay.mjs (real capture)", bash(/replay\.mjs/)],
	["shoot.mjs --test (trial)", bash(/shoot\.mjs[^\n]*--test/)],
	["shoot.mjs (other)", bash(/shoot\.mjs/)],
	["live.mjs", bash(/live\.mjs/)],
	["still.mjs (frames)", bash(/still\.mjs/)],
	["preflight.mjs", bash(/preflight\.mjs/)],
	["view image", (t) => t.name === "Read" && /\.(png|jpe?g)$/i.test(t.input.file_path)],
	["read docs and code", (t) => t.name === "Read" || t.name === "Grep" || t.name === "Glob" || reads(t)],
	["write scenario", (t) => t.name === "Write" || t.name === "Edit"],
	["other shell", (t) => t.name === "Bash"],
	["other tool", () => true],
]
// Heredoc bodies are file contents, not commands, so they do not decide the stage.
const bare = (tool) => (tool.name === "Bash" ? { ...tool, input: { command: tool.input.command.replace(/<<-?\s*['"]?(\w+)['"]?[^\n]*\n[\s\S]*?\n\1(?=\n|$)/g, "<<heredoc") } } : tool)
const stageOf = (tool) => STAGES.find(([, test]) => test(bare(tool)))[0]

const pairs = process.argv.slice(2)
if (!pairs.length || pairs.length % 2) throw new Error("usage: node analyze.mjs <label> <transcript.jsonl> [...]")
console.log("run\tstage\tseconds\tcalls")
const counts = []
for (let i = 0; i < pairs.length; i += 2) {
	const [label, file] = pairs.slice(i, i + 2)
	const lines = readFileSync(file, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l))
	const events = []
	const tools = new Map()
	for (const line of lines) {
		if (line.type !== "assistant" && line.type !== "user") continue
		const t = Date.parse(line.timestamp)
		for (const part of Array.isArray(line.message?.content) ? line.message.content : []) {
			if (part.type === "tool_use") {
				tools.set(part.id, { name: part.name, input: part.input })
				events.push({ t, start: part.id })
			}
			if (part.type === "tool_result") events.push({ t, end: part.tool_use_id })
		}
		events.push({ t, line: line.type })
	}
	events.sort((a, b) => a.t - b.t)
	const first = events[0].t
	const last = events.findLast((e) => e.line === "assistant").t
	const time = new Map()
	const calls = new Map()
	const running = []
	let turns = 0
	let at = first
	const add = (stage, ms) => time.set(stage, (time.get(stage) ?? 0) + ms)
	for (const e of events) {
		if (e.t > last) break
		add(running.length ? stageOf(tools.get(running[0])) : "model turns", e.t - at)
		at = e.t
		if (e.start) {
			if (!running.length) turns++
			running.push(e.start)
			const stage = stageOf(tools.get(e.start))
			calls.set(stage, (calls.get(stage) ?? 0) + 1)
		}
		if (e.end) running.splice(running.indexOf(e.end), 1)
	}
	turns++ // the closing reply
	calls.set("model turns", turns)
	for (const [stage, ms] of [...time].sort((a, b) => b[1] - a[1])) console.log(`${label}\t${stage}\t${(ms / 1000).toFixed(1)}\t${calls.get(stage) ?? ""}`)
	console.log(`${label}\ttotal\t${((last - first) / 1000).toFixed(1)}\t`)
	counts.push(label)
}
