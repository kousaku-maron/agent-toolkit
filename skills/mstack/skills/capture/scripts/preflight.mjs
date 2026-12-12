#!/usr/bin/env node
// 撮る前に、Playwright とブラウザがあるかを確かめる。足りなくても入れず、入れるコマンドを出す。
//   node preflight.mjs
import { CaptureError, checkBrowser } from "./browser.mjs"

checkBrowser().then(
	(channel) => console.log(`撮れる: ${channel}`),
	(e) => {
		console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
		process.exitCode = 1
	},
)
