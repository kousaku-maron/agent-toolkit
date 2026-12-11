// 2本の撮影の場面（say の区切り）をそろえる計算。ブラウザにもそのまま渡すので、import を使わない。

// 各場面の長さは、長い方に合わせる。短い方は、次の場面に入る直前のコマで待つ。
// scenes は、撮影ごとの場面の開始時刻(ms)。durations は、撮影ごとの長さ(ms)。
export function alignScenes(scenes, durations) {
	if (scenes.some((s) => s.length !== scenes[0].length)) {
		throw new Error(`場面の数が違う (${scenes.map((s) => s.length).join(" と ")})。修正前と修正後で say の回数をそろえる`)
	}
	let start = 0
	return scenes[0].map((_, i) => {
		const parts = scenes.map((s, k) => ({ from: s[i], to: i + 1 < s.length ? s[i + 1] - 1 : durations[k] }))
		const scene = { start, length: Math.max(...scenes.map((s, k) => (s[i + 1] ?? durations[k]) - s[i])), parts }
		start += scene.length
		return scene
	})
}

// 動画の時刻 t を、take 番目の撮影の時刻に直す。
export function takeTime(aligned, take, t) {
	const scene = aligned.findLast((s) => s.start <= t) ?? aligned[0]
	const { from, to } = scene.parts[take]
	return Math.min(from + Math.max(0, t - scene.start), to)
}

// 撮影の時刻 t を、動画の時刻に直す。
export function videoTime(aligned, take, t) {
	const scene = aligned.findLast((s) => s.parts[take].from <= t) ?? aligned[0]
	return scene.start + t - scene.parts[take].from
}

// 待ち時間を早送りに縮める。waits は撮影中の待ち { from, to }(ms)。2秒に満たない待ちは、そのまま残す。
// now(t) は撮影の時刻を縮めた後の時刻に直す。spans は早送りになった区間で、字幕の横の印に使う。
export function squeezeWaits(waits) {
	const PLAY_MS = 1500
	const long = waits.filter((w) => w.to - w.from >= 2000)
	const now = (t) => t - long.reduce((cut, w) => cut + Math.max(0, Math.min(t, w.to) - w.from) * (1 - PLAY_MS / (w.to - w.from)), 0)
	const spans = long.map((w) => ({ t: now(w.from), ms: PLAY_MS, text: `${Math.round((w.to - w.from) / 1000)}秒を早送り` }))
	return { now, spans }
}

// 縮めた区間ではコマが詰まり、再生のときの読み込みが追いつかない。1/30秒ごとに最後の1コマだけを残す。
export function thinFrames(frames) {
	const slot = (f) => Math.floor((f.t * 30) / 1000)
	return frames.filter((f, i) => i + 1 === frames.length || slot(f) !== slot(frames[i + 1]))
}
