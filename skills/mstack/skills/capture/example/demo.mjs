// 予定をキーで保存し、確認と完了のダイアログを経て「保存済み」になるまで。
// 操作の台本の例。スクロールした状態の固定バー、2種類のダイアログ、キー操作、長い待ち、隠す要素を含む。
export default {
	form: "video",
	mask: ["#user"],
	async open({ page, url }) {
		await page.goto(url)
		await page.mouse.wheel(0, 900)
		await page.waitForFunction(() => scrollY > 800)
	},
	async run({ page, say, zoom, zoomOut, frame, click, key, fast, cover, wait }) {
		const confirm = page.getByRole("dialog", { name: "確認" })
		const done = page.getByRole("dialog", { name: "完了" })
		const state = page.locator("#state")
		await say("予定を直した。まだ保存していない")
		await wait(1500)
		await zoom(state)
		await wait(1000)

		await say("キーで保存する")
		await key("Control+s")
		await zoom(confirm)
		await wait(1200)

		await say("「保存する」を押す")
		await click(confirm.getByRole("button", { name: "保存する" }))
		await zoom(done)
		await fast(() => done.getByText("保存しました。").waitFor())
		await wait(800)

		await say("閉じると、保存済みになる")
		await click(done.getByRole("button", { name: "閉じる" }))
		await zoom(state)
		await frame(state)
		await wait(1800)
		if ((await state.textContent()) !== "保存済み") throw new Error("保存済みになっていない")
		await cover()
		await frame(null)
		await zoomOut()
		await wait(500)
	},
}
