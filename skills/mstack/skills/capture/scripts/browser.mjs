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

// 撮れるかだけを確かめる。動いたブラウザの種類を返す。
export async function checkBrowser() {
	const { browser, channel } = await start()
	await browser.close()
	return channel
}

// 対象のリポジトリの Playwright は使わない。版が古いと、コマを受け取る screencast API がない。
async function start(args = []) {
	let chromium
	try {
		;({ chromium } = createRequire(join(HOME, "index.js"))("playwright-core"))
	} catch {
		throw new CaptureError(
			`Playwright がない。次の順に入れる。2つ目は Chrome がないときだけ要る。\n  npm install --prefix "${HOME}" playwright-core@${VERSION}\n  ${INSTALL_BROWSER}`,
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
	throw new CaptureError(`ブラウザを起動できない。Chrome がなければ入れる: ${INSTALL_BROWSER}\n${errors.join("\n")}`)
}
