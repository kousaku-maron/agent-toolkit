#!/usr/bin/env node
// Searches scenarios and .agents/capture.md, before they are committed, for what looks like personal information, keys, or production URLs.
// It cannot find things like real people's names, so read the contents even when it finds nothing.
//   node scan.mjs <file...>
import { readFile } from "node:fs/promises"
import { CaptureError } from "./browser.mjs"

const RESERVED_TLDS = ["example", "test", "invalid", "localhost"]
const LOCAL_HOSTS = ["127.0.0.1", "[::1]"]

const allowedDomain = (domain) => {
	const d = domain.toLowerCase()
	return /(^|\.)example\.(com|org|net)$/.test(d) || RESERVED_TLDS.includes(d.split(".").at(-1))
}

const KINDS = [
	{ kind: "email address", re: /[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}/g, allowed: (m) => allowedDomain(m.split("@")[1]) },
	{ kind: "URL", re: /https?:\/\/(\[[^\]\s]*\]|[^\s/:?#"'`<>)\]]+)/g, allowed: (m, host) => LOCAL_HOSTS.includes(host.toLowerCase()) || allowedDomain(host) },
	{ kind: "personal path", re: /\/[U]sers\/[A-Za-z0-9_][^\s"'`]*|(?<![\w}.~-])\/[h]ome\/[a-z_][a-z0-9_-]*|[A-Za-z]:\\[U]sers\\[^\s"'`\\]+/g },
	// Keys shaped like PRIVATE_RE in dev/check-repo.sh, and lines that set a password or similar.
	{ kind: "key", re: /gh[pousr]_[A-Za-z0-9]{36}|github_[p]at_[A-Za-z0-9_]{22}|(?<![A-Za-z0-9])[s]k-[A-Za-z0-9_-]{20}|xox[abprs]-[A-Za-z0-9-]{10}|AKI[A][0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----/g },
	{ kind: "key", re: /[\w-]*(password|passwd|secret|token|api[_-]?key)["']?\s*[:=]\s*["'][^"'\s]{8,}["']/gi },
]

async function main() {
	const files = process.argv.slice(2)
	if (!files.length) throw new CaptureError("usage: node scan.mjs <file...>")
	let hits = 0
	for (const file of files) {
		const lines = (await readFile(file, "utf8")).split("\n")
		lines.forEach((line, i) => {
			for (const { kind, re, allowed } of KINDS) {
				for (const [match, group] of line.matchAll(re)) {
					if (allowed?.(match, group)) continue
					console.log(`${file}:${i + 1}: ${kind}: ${match}`)
					hits++
				}
			}
		})
	}
	if (hits) {
		console.error(`capture: ${hits} place(s) could not be confirmed as made up. Replace them with made-up values, example.com, or localhost`)
		process.exitCode = 1
	} else {
		console.log(`Nothing found: ${files.length} file(s)`)
	}
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
