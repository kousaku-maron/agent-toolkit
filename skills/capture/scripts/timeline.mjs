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
