// Math that lines up the scenes (split by say) of two takes. It is also passed to the browser as is, so it uses no imports.

// Each scene lasts as long as the longer side. The shorter side holds the frame just before its next scene.
// scenes holds each take's scene start times (ms). durations holds each take's length (ms).
export function alignScenes(scenes, durations) {
	if (scenes.some((s) => s.length !== scenes[0].length)) {
		throw new Error(`the scene counts differ (${scenes.map((s) => s.length).join(" vs ")}). Use the same number of say calls before and after the fix`)
	}
	let start = 0
	return scenes[0].map((_, i) => {
		const parts = scenes.map((s, k) => ({ from: s[i], to: i + 1 < s.length ? s[i + 1] - 1 : durations[k] }))
		const scene = { start, length: Math.max(...scenes.map((s, k) => (s[i + 1] ?? durations[k]) - s[i])), parts }
		start += scene.length
		return scene
	})
}

// Converts video time t to the time in take number take.
export function takeTime(aligned, take, t) {
	const scene = aligned.findLast((s) => s.start <= t) ?? aligned[0]
	const { from, to } = scene.parts[take]
	return Math.min(from + Math.max(0, t - scene.start), to)
}

// Converts take time t to video time.
export function videoTime(aligned, take, t) {
	const scene = aligned.findLast((s) => s.parts[take].from <= t) ?? aligned[0]
	return scene.start + t - scene.parts[take].from
}

// Shrinks waits into fast-forwards. waits holds the waits during the take as { from, to } (ms). Waits under 2 seconds stay as they are.
// now(t) converts a take time to the time after shrinking. spans are the fast-forwarded stretches, used for the label beside the caption.
export function squeezeWaits(waits) {
	const PLAY_MS = 1500
	const long = waits.filter((w) => w.to - w.from >= 2000)
	const now = (t) => t - long.reduce((cut, w) => cut + Math.max(0, Math.min(t, w.to) - w.from) * (1 - PLAY_MS / (w.to - w.from)), 0)
	const spans = long.map((w) => ({ t: now(w.from), ms: PLAY_MS, text: `Fast-forward ${Math.round((w.to - w.from) / 1000)}s` }))
	return { now, spans }
}

// Shrunk stretches pack frames so densely that loading cannot keep up during playback. Keeps only the last frame in each 1/30 second.
export function thinFrames(frames) {
	const slot = (f) => Math.floor((f.t * 30) / 1000)
	return frames.filter((f, i) => i + 1 === frames.length || slot(f) !== slot(frames[i + 1]))
}
