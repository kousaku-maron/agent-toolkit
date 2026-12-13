#!/usr/bin/env node
// Turns a video frame into a PNG. With seconds set to all, lays out the frame at each second and the last frame, six per sheet, as <output>-1.png, <output>-2.png, and so on.
//   node still.mjs <video> <seconds|all> <output.png>
import { readFile, writeFile } from "node:fs/promises"
import { CaptureError, launch } from "./browser.mjs"

async function main() {
	const [video, seconds, out] = process.argv.slice(2)
	if (!video || !out || (seconds !== "all" && Number.isNaN(Number(seconds)))) throw new CaptureError("usage: node still.mjs <video> <seconds|all> <output.png>")
	const browser = await launch()
	try {
		const page = await browser.newPage()
		const type = video.endsWith(".webm") ? "video/webm" : "video/mp4"
		const url = "http://capture.localhost/"
		await page.route(`${url}**`, async (route) => (route.request().url() === url ? route.fulfill({ contentType: "text/html", body: "<!doctype html>" }) : route.fulfill({ contentType: type, body: await readFile(video) })))
		await page.goto(url)
		const images = await page.evaluate(grab, seconds === "all" ? null : Number(seconds))
		for (const [i, image] of images.entries()) {
			const file = seconds === "all" ? `${out.replace(/\.png$/, "")}-${i + 1}.png` : out
			await writeFile(file, Buffer.from(image, "base64"))
			console.log(`Image: ${file}`)
		}
	} finally {
		await browser.close()
	}
}

// Runs in the browser. When at is null, covers the whole video.
async function grab(at) {
	const video = document.createElement("video")
	video.src = URL.createObjectURL(await (await fetch("/video")).blob())
	await new Promise((ok, ng) => {
		video.onloadeddata = ok
		video.onerror = () => ng(new Error("cannot load the video"))
	})
	const times = at === null ? [...Array.from({ length: Math.ceil(video.duration) }, (_, i) => i), video.duration] : [at]
	const perSheet = at === null ? 6 : 1
	const columns = at === null ? 2 : 1
	const width = at === null ? Math.min(960, video.videoWidth) : video.videoWidth
	const height = Math.round((video.videoHeight * width) / video.videoWidth)
	const images = []
	for (let first = 0; first < times.length; first += perSheet) {
		const part = times.slice(first, first + perSheet)
		const canvas = document.createElement("canvas")
		canvas.width = width * columns
		canvas.height = height * Math.ceil(part.length / columns)
		const g = canvas.getContext("2d")
		for (const [i, t] of part.entries()) {
			await new Promise((ok) => {
				video.onseeked = ok
				video.currentTime = t
			})
			g.drawImage(video, (i % columns) * width, Math.floor(i / columns) * height, width, height)
		}
		images.push(canvas.toDataURL("image/png").split(",")[1])
	}
	return images
}

main().catch((e) => {
	console.error(e instanceof CaptureError ? `capture: ${e.message}` : e)
	process.exitCode = 1
})
