// Saves an event with a key, through the confirm and done dialogs, until it shows "Saved".
// An example action scenario. It has a fixed bar on a scrolled page, two kinds of dialogs, a key press, a long wait, and a hidden element.
export default {
	form: "video",
	mask: ["#user"],
	async open({ page, url }) {
		await page.goto(url)
		await page.mouse.wheel(0, 900)
		await page.waitForFunction(() => scrollY > 800)
	},
	async run({ page, say, zoom, zoomOut, frame, click, key, fast, cover, wait }) {
		const confirm = page.getByRole("dialog", { name: "Confirm" })
		const done = page.getByRole("dialog", { name: "Done" })
		const state = page.locator("#state")
		await say("The event is edited but not saved yet")
		await wait(1500)
		await zoom(state)
		await wait(1000)

		await say("Save with a key")
		await key("Control+s")
		await zoom(confirm)
		await wait(1200)

		await say('Press "Save changes"')
		await click(confirm.getByRole("button", { name: "Save changes" }))
		await zoom(done)
		await fast(() => done.getByText("Done saving.").waitFor())
		await wait(800)

		await say("Closing the dialog shows Saved")
		await click(done.getByRole("button", { name: "Close" }))
		await zoom(state)
		await frame(state)
		await wait(1800)
		if ((await state.textContent()) !== "Saved") throw new Error("the state is not Saved")
		await cover()
		await frame(null)
		await zoomOut()
		await wait(500)
	},
}
