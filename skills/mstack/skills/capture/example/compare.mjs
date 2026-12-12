// 「+1時間」を押すと、リンクの時刻のほかに %20 と ~ まで変わっていたのを直した前後。
// バグ修正の台本の例。修正前と修正後で同じ手順を撮る。say の回数は前後でそろえる。
export default {
	form: "compare",
	async open({ page, url }) {
		await page.goto(url)
	},
	async run({ page, side, say, zoom, zoomOut, frame, click, cover, wait }) {
		const link = page.getByLabel("リンク")
		await say("押す前のリンク")
		await wait(1000)
		await zoom(link)
		await frame(link)
		await wait(1800)

		await say("「+1時間」を押す")
		await click(page.getByRole("button", { name: "+1時間" }))
		await wait(800)

		await say(side === "before" ? "時刻のほかに %20 と ~ も変わる" : "変わるのは時刻だけ")
		await wait(2500)
		const want = side === "before" ? "a+b%7Ec" : "a%20b~c"
		if (!(await link.inputValue()).includes(want)) throw new Error("押した後のリンクが違う")
		await cover()
		await frame(null)
		await zoomOut()
		await wait(500)
	},
}
