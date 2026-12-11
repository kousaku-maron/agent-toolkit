#!/usr/bin/env node
// 動画の指定した秒のコマを PNG にする。
//   node still.mjs <動画> <秒> <出力.png>
import { readFile } from "node:fs/promises"
import { CaptureError, launch } from "./browser.mjs"

async function main() {
	const [video, seconds, out] = process.argv.slice(2)
	if (!video || !out || Number.isNaN(Number(seconds))) throw new CaptureError("使い方: node still.mjs <動画> <秒> <出力.png>")
	const browser = await launch()
	try {
		const page = await browser.newPage()
		const type = video.endsWith(".webm") ? "video/webm" : "video/mp4"
		const url = "http://capture.localhost/"
		await page.route(`${url}**`, async (route) =>
			route.request().url() === url ? route.fulfill({ contentType: "text/html", body: "<body style='margin:0'><video style='display:block'>" }) : route.fulfill({ contentType: type, body: await readFile(video) }))
		await page.goto(url)
		const size = await page.evaluate(async (t) => {
			const v = document.querySelector("video")
			v.src = URL.createObjectURL(await (await fetch("/video")).blob())
			await new Promise((ok, ng) => { v.onloadeddata = ok; v.onerror = () => ng(new Error("動画を読み込めない")) })
			await new Promise((ok) => { v.onseeked = ok; v.currentTime = t })
			return { width: v.videoWidth, height: v.videoHeight }
		}, Number(seconds))
		await page.setViewportSize(size)
		await page.locator("video").screenshot({ path: out })
	} finally {
		await browser.close()
	}
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
