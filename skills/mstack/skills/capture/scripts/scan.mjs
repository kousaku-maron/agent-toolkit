#!/usr/bin/env node
// コミットする前の台本と .agents/capture.md から、個人情報、鍵、本番の URL らしいものを探す。
// 実在の人の名前などは見つけられないので、出なくても中身は読む。
//   node scan.mjs <ファイル...>
import { readFile } from "node:fs/promises"
import { CaptureError } from "./browser.mjs"

const RESERVED_TLDS = ["example", "test", "invalid", "localhost"]
const LOCAL_HOSTS = ["127.0.0.1", "[::1]"]

const allowedDomain = (domain) => {
	const d = domain.toLowerCase()
	return /(^|\.)example\.(com|org|net)$/.test(d) || RESERVED_TLDS.includes(d.split(".").at(-1))
}

const KINDS = [
	{ kind: "メールアドレス", re: /[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}/g, allowed: (m) => allowedDomain(m.split("@")[1]) },
	{ kind: "URL", re: /https?:\/\/(\[[^\]\s]*\]|[^\s/:?#"'`<>)\]]+)/g, allowed: (m, host) => LOCAL_HOSTS.includes(host.toLowerCase()) || allowedDomain(host) },
	{ kind: "個人のパス", re: /\/[U]sers\/[A-Za-z0-9_][^\s"'`]*|(?<![\w}.~-])\/[h]ome\/[a-z_][a-z0-9_-]*|[A-Za-z]:\\[U]sers\\[^\s"'`\\]+/g },
	// dev/check-repo.sh の PRIVATE_RE と同じ形の鍵と、パスワードなどを書いた行。
	{ kind: "鍵", re: /gh[pousr]_[A-Za-z0-9]{36}|github_[p]at_[A-Za-z0-9_]{22}|(?<![A-Za-z0-9])[s]k-[A-Za-z0-9_-]{20}|xox[abprs]-[A-Za-z0-9-]{10}|AKI[A][0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----/g },
	{ kind: "鍵", re: /[\w-]*(password|passwd|secret|token|api[_-]?key)["']?\s*[:=]\s*["'][^"'\s]{8,}["']/gi },
]

async function main() {
	const files = process.argv.slice(2)
	if (!files.length) throw new CaptureError("使い方: node scan.mjs <ファイル...>")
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
		console.error(`capture: ${hits} か所が、架空のものか確かめられない。架空の値か example.com、localhost に替える`)
		process.exitCode = 1
	} else {
		console.log(`見つからなかった: ${files.length} ファイル`)
	}
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
