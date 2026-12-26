// The review-desk sidebar lists my open PRs that have a local worktree, and clicking one opens that worktree.
// Start the app with apps/vscode-extension-review-desk/scripts/serve-web-demo.mjs (see .agents/capture.md).
const webview = (page) => page.frameLocator("iframe.webview.ready").frameLocator("#active-frame")

export default {
	form: "video",
	async open({ page, url }) {
		// The capture browser is Japanese, and VS Code for the Web then loads a language pack that does not match
		// its build and shows the wrong texts. Without the pack it stays in English.
		await page.route(/vscode-unpkg\.net\/(nls|_lp)\//, (route) => route.abort())
		await page.goto(url)
		await page.locator(".activitybar a.action-label[aria-label=\"Review Desk\"]").waitFor()
		// The workbench keeps laying itself out for a moment after it appears.
		await page.waitForTimeout(3000)
	},
	async run({ page, say, zoom, zoomOut, frame, click, fast, cover, wait }) {
		await say("VS Code with the review-desk extension")
		await wait(1200)

		await say("Open Review Desk in the Activity Bar")
		await click(page.locator(".activitybar a.action-label[aria-label=\"Review Desk\"]"))
		const list = webview(page).locator("#list")
		await fast(() => list.getByText("Prepare the payment tests").waitFor())
		const sidebar = page.locator(".part.sidebar")
		await zoom(sidebar, 1.6)
		await wait(800)

		await say("My open PRs that have a worktree")
		await frame(sidebar)
		await wait(2500)
		const rows = (await list.locator(".row").allInnerTexts()).map((t) => t.trim())
		const want = ["docs-site", "Add a dark mode to the docs", "sample-app", "Filter search results by tag", "Prepare the payment tests"]
		if (JSON.stringify(rows) !== JSON.stringify(want)) throw new Error(`unexpected rows: ${JSON.stringify(rows)}`)
		await frame(null)

		await say("Click a PR to open its worktree")
		const row = list.locator(".row.pr", { hasText: "Add a dark mode to the docs" })
		await zoomOut()
		await click(row)
		await fast(() => page.waitForURL(/folder=.*dark-mode/))
		const title = page.locator(".command-center")
		await fast(async () => {
			await title.getByText("dark-mode").waitFor()
			// The new window keeps laying itself out for a moment.
			await page.waitForTimeout(3000)
		})

		await say("The window now has that worktree open")
		await zoom(title, 1.8)
		await frame(title)
		await wait(2500)
		await cover()
		await frame(null)
		await zoomOut()
		await wait(1500)

		await say("Back in Review Desk, its PR is selected")
		await click(page.locator(".activitybar a.action-label[aria-label=\"Review Desk\"]"))
		const selected = webview(page).locator(".row.pr[aria-selected=true]")
		await fast(() => selected.getByText("Add a dark mode to the docs").waitFor())
		await zoom(page.locator(".part.sidebar"), 1.6)
		await wait(2500)
		await zoomOut()
		await wait(500)
	},
}
