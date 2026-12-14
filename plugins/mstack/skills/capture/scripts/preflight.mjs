#!/usr/bin/env node
// Before capturing, checks that Playwright and a browser are present. Installs nothing; prints the install commands instead.
//   node preflight.mjs
import { CaptureError, checkBrowser } from "./browser.mjs"

checkBrowser().then(
	(channel) => console.log(`Ready: ${channel}`),
	(e) => {
		console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
		process.exitCode = 1
	},
)
