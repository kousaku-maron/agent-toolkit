# Writing scenarios

Follow `<skill>/example/demo.mjs` (actions) and `<skill>/example/compare.mjs` (before and after). Stills come from the same scenarios.

Write one scenario per screen or feature at `.agents/capture/<name>.mjs` in the target repository. From then on, `replay.mjs` recaptures it without AI.

- Make line 1 a comment that says in one sentence what the scenario shows. The next capture picks scenarios by this line.
- Use only the `url` passed to `open` for URLs. Move to other screens with `new URL("/settings", url)`. A URL starting with `http://` cannot be captured in another environment.

## Scenario fields

| Field | Content |
|---|---|
| `form` | The form. One of `video` (a video of the actions), `still` (one still image), `compare` (before and after videos side by side), or `compare-still` (before and after stills side by side). Required |
| `open({ page, url, side })` | Runs before capturing starts. Logs in and goes to the starting screen |
| `run({ page, side, ... })` | The actions to capture. Throws if a result differs from the expectation |
| `viewport` | Screen size. Defaults to 1280×720. Do not use `setViewportSize` |
| `mask` | An array of CSS selectors for elements to hide. They become gray boxes in every frame |

## What `run` gets

| Name | What it does |
|---|---|
| `say(text)` | Changes the caption. This marks a scene boundary |
| `zoom(element, scale)`, `zoomOut()` | Zooms in, zooms back out. Scale defaults to 2. A large element lowers it to a scale that fits |
| `frame(element)`, `frame(null)` | Adds or removes the red frame |
| `click(element)`, `type(element, text)`, `hover(element)` | Moves the cursor and acts |
| `key("Control+s")` | Presses keys and shows them beside the caption |
| `fast(waitFunction)` | Shrinks a wait of 2 seconds or more to 1.5 seconds and shows the seconds cut beside the caption |
| `cover()` | Uses the current scene for the video's first frame and for stills |
| `wait(ms)` | Waits |

Capture stops with an error when a position shifts, a caption does not fit, a `mask` element is not found, or a call lacks `await`. Fix the scenario as the message says.

`shoot.mjs --dry` skips `wait` and the zoom and cursor animations, but runs the waits inside `fast`. Put every wait for the app inside `fast`, so a dry run waits for it too.

## Presentation

- **Start.** Show the screen unzoomed for at least 1 second so viewers know which screen it is. Keep the whole thing under 30 seconds.
- **Zoom.** Zoom in before acting, and only when the change is small. Use a scale that keeps the action and the result in one view, and do not move until the result has been shown. Do not zoom when the whole screen changes.
- **Red frame.** One on the result is enough. Capture stops if a framed element moves or disappears, so call `frame(null)` first.
- **Captions.** One thing per caption, in a short sentence. When `render.mjs` says there is not enough time to read, shorten the sentence or add a `wait`.
- **Actions.** The cursor stays over the part it pressed. To show a part's color or marker change, `hover` a nearby element. Press keys with `key`.
- **Waits.** Put waits such as loading inside `fast`. Show results outside `fast`, for long enough to read.
- **First frame.** Call `cover()` in the scene where the last caption has come true. In a comparison, call it on both sides.
- **Personal information.** Use `mask` only when you cannot prepare made-up data. Do not use it if the gray box would cover the change the last caption describes.

## Comparisons

Use the same scenario for before and after, with the same number of `say` calls. Scene lengths line up automatically. Vary only captions and expected results by `side`. In a comparison that shows a speed difference, do not use `fast`; the shrunk side would look faster.

## External forms

External forms such as payment forms reformat input, fill in addresses, and recompute amounts in the background after you type. An element being visible and clickable does not mean that work is done. Clicking the next thing before it finishes silently stalls or fails.

- After each input, before the next action, wait for a sign that it finished: the reformatted value, the response to the request that input sent, a button's state, the total display, and so on. Waiting a fixed time with `wait` is the last resort when there is no sign.
- Put the waits inside `fast`. That also shrinks long waits where the screen barely moves.
- If you set up `page.route`, remove it with `page.unrouteAll()` before moving to the external site. Otherwise it blocks that site's requests too.

```js
const card = page.getByLabel("Card number")
await type(card, "4242424242424242")
await fast(() => page.waitForFunction(() => document.querySelector("#card").value === "4242 4242 4242 4242"))

const address = page.waitForResponse((r) => r.url().includes("/address") && r.ok()) // start waiting before typing
await type(page.getByLabel("Postal code"), "1000001")
await fast(async () => {
	await address
	await page.locator("#total").getByText("Calculating").waitFor({ state: "hidden" })
})
await click(page.getByRole("button", { name: "Pay" }))
```

## Watch out for

- Call `zoomOut()` before any action that navigates to another page.
- To show the inside of a cross-site iframe, first scroll to the `<iframe>` itself.
- Browser dialogs such as `window.confirm`, an open `<select>` list, other tabs, and sound are not captured. If what you want to show is one of these, say so.
