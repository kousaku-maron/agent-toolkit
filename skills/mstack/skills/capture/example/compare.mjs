// Before and after the fix: pressing "+1 hour" changed %20 and ~ in the link, not just the time.
// An example bug-fix scenario. It captures the same steps before and after the fix. Keep the number of say calls the same on both sides.
export default {
	form: "compare",
	async open({ page, url }) {
		await page.goto(url)
	},
	async run({ page, side, say, zoom, zoomOut, frame, click, cover, wait }) {
		const link = page.getByLabel("Link")
		await say("The link before pressing")
		await wait(1000)
		await zoom(link)
		await frame(link)
		await wait(1800)

		await say('Press "+1 hour"')
		await click(page.getByRole("button", { name: "+1 hour" }))
		await wait(800)

		await say(side === "before" ? "%20 and ~ change along with the time" : "Only the time changes")
		await wait(2500)
		const want = side === "before" ? "a+b%7Ec" : "a%20b~c"
		if (!(await link.inputValue()).includes(want)) throw new Error("the link after pressing is wrong")
		await cover()
		await frame(null)
		await zoomOut()
		await wait(500)
	},
}
