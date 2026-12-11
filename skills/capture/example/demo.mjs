// 新しい画面の台本。スクロールした状態の固定バーと、2種類のダイアログを拡大する。
export default {
	async open({ page, url }) {
		await page.goto(url)
	},
	async run({ page, say, zoom, zoomOut, frame, click, wait }) {
		const save = page.getByRole("button", { name: "保存", exact: true })
		const confirm = page.getByRole("dialog", { name: "確認" })
		const done = page.getByRole("dialog", { name: "完了" })
		await say("下へスクロールしても、保存ボタンは見えている")
		await page.mouse.wheel(0, 900)
		await wait(700)
		await zoom(page.locator("#bar").getByRole("button"))
		await frame(save)
		await wait(1200)
		await frame(null)

		await say("「保存」を押すと、確認が出る")
		await click(save)
		await zoom(confirm)
		await frame(confirm)
		await wait(1200)
		await frame(null)

		await say("「保存する」を押すと、完了を知らせる")
		await click(confirm.getByRole("button", { name: "保存する" }))
		await zoom(done)
		await frame(done)
		await wait(1500)
		await frame(null)

		await say("閉じると、保存済みになる")
		await click(done.getByRole("button", { name: "閉じる" }))
		await zoomOut()
		await frame(page.locator("#state"))
		await wait(1500)
	},
}
