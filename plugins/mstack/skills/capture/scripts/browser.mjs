import { existsSync } from "node:fs"
import { createRequire } from "node:module"
import { homedir } from "node:os"
import { join } from "node:path"

export class CaptureError extends Error {}

// Playwright drives the browser. Mediabunny packs the frames that render.mjs encodes in the browser into an mp4 or webm file.
const PACKAGES = "playwright-core@1.65.0 mediabunny@1.66.5"
const HOME = join(process.env.XDG_CACHE_HOME || join(homedir(), ".cache"), "agent-toolkit", "capture")
export const MEDIABUNNY = join(HOME, "node_modules", "mediabunny", "dist", "bundles", "mediabunny.min.mjs")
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
		if (!existsSync(MEDIABUNNY)) throw new Error()
	} catch {
		throw new CaptureError(
			`Playwright or Mediabunny is missing. Install them with these commands, in order. The second is needed only without Chrome.\n  npm install --prefix "${HOME}" ${PACKAGES}\n  ${INSTALL_BROWSER}`,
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
