import { createRequire } from "node:module"
import { homedir } from "node:os"
import { join } from "node:path"

export class CaptureError extends Error {}

const VERSION = "1.65.0"
const HOME = join(process.env.XDG_CACHE_HOME || join(homedir(), ".cache"), "agent-toolkit", "capture")
const INSTALL_BROWSER = `"${HOME}/node_modules/.bin/playwright-core" install chromium`

export async function launch(args = []) {
	return (await start(args)).browser
}

export async function checkBrowser() {
	const { browser, channel } = await start()
	await browser.close()
	return channel
}

// Do not use the target repository's Playwright. Older versions lack the screencast API that delivers frames.
async function start(args = []) {
	let chromium
	try {
		;({ chromium } = createRequire(join(HOME, "index.js"))("playwright-core"))
	} catch {
		throw new CaptureError(
			`Playwright is missing. Install it with these commands, in order. The second is needed only without Chrome.\n  npm install --prefix "${HOME}" playwright-core@${VERSION}\n  ${INSTALL_BROWSER}`,
		)
	}
	const errors = []
	for (const channel of ["chrome", "chromium"]) {
		try {
			return { browser: await chromium.launch({ channel, args }), channel }
		} catch (e) {
			errors.push(`${channel}: ${e.message.split("\n")[0]}`)
		}
	}
	throw new CaptureError(`Cannot start a browser. Without Chrome, install one: ${INSTALL_BROWSER}\n${errors.join("\n")}`)
}
