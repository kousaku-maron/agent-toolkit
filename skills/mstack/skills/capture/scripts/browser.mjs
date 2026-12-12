import { createRequire } from "node:module"
import { homedir } from "node:os"
import { join } from "node:path"

export class CaptureError extends Error {}

const VERSION = "1.65.0"
const HOME = join(process.env.XDG_CACHE_HOME || join(homedir(), ".cache"), "agent-toolkit", "capture")

// 対象のリポジトリの Playwright は使わない。版が古いと、コマを受け取る screencast API がない。
export async function launch(args = []) {
	let chromium
	try {
		;({ chromium } = createRequire(join(HOME, "index.js"))("playwright-core"))
	} catch {
		throw new CaptureError(`Playwright がない。入れる: npm install --prefix "${HOME}" playwright-core@${VERSION}`)
	}
	const errors = []
	for (const channel of ["chrome", "chromium"]) {
		try {
			return await chromium.launch({ channel, args })
		} catch (e) {
			errors.push(`${channel}: ${e.message.split("\n")[0]}`)
		}
	}
	throw new CaptureError(`ブラウザを起動できない。Chrome がなければ入れる: "${HOME}/node_modules/.bin/playwright-core" install chromium\n${errors.join("\n")}`)
}
