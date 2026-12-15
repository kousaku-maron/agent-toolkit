# capture first-shot timing

An experiment, not part of the plugin. It asks whether `/mstack:capture` takes less time on a first capture (no saved scenario yet) when the agent builds the scenario by driving a live browser one step at a time (`live.mjs`) than when it writes the whole scenario and then runs a `shoot.mjs --test` trial.

## Files

| File | What it does |
|---|---|
| `bench-replay.mjs` | Times each stage that `replay.mjs` runs (browser start, shoot, render, still), N times, and prints the median and range. |
| `analyze.mjs` | Splits an agent transcript (Claude Code JSONL) into model time and time per tool stage, and counts turns and replays. |
| `setup-target.sh` | Makes a throwaway target repository in a new `mktemp -d` folder, holding one static page as the app. |
| `live.mjs` | The prototype. Keeps one browser open, runs each step the agent sends, prints the accessibility tree, keeps the steps that worked, and saves them as `.agents/capture/<name>.mjs`. |
| `smoke-live.sh` | Drives `live.mjs` on the example page with no AI, checks that it refuses three known-bad steps, and checks that `replay.mjs` prints `ok` for the saved scenario. |
| `fixtures/tasks.html` | A second made-up page, with a sign-in step, a 3-second list load, and a counter. Sign in as demo / demo. |

## Rerun

```bash
# Stages of replay.mjs, 5 runs
node bench-replay.mjs 5 ../../skills/capture/example/demo.mjs --url "file://$PWD/../../skills/capture/example/page.html"

# The prototype without AI
./smoke-live.sh

# One timed agent run: make a target, give an agent the brief below, then split its transcript
./setup-target.sh fixtures/tasks.html
node analyze.mjs <label> <path to the agent's transcript .jsonl>
```

Each timed run gives a fresh agent the same brief: the user request, the target folder and URL, "follow SKILL.md", "answer the fresh-eyes review yourself", and "do not commit". For the prototype, the brief also replaces step 4's hand-written scenario and `--test` trial with `live.mjs`.

## Results

Measured on Linux (WSL2, 6 cores) with Chrome. The load average was 4 to 6 from other work during every run. Runs are wall-clock seconds from the agent's first message to its last.

### replay.mjs on example/demo.mjs, 5 runs

| Stage | Median s | Range s |
|---|---|---|
| Browser start and close | 0.6 | 0.5 to 0.7 |
| shoot.mjs | 19.8 | 19.6 to 20.3 |
| (video length) | 15.9 | 15.7 to 16.4 |
| render.mjs | 17.0 | 16.7 to 18.0 |
| still.mjs | 1.7 | 1.7 to 3.0 |
| replay.mjs, whole | 38.8 | 37.9 to 40.1 |

Recording and rendering both run at real time, so `replay.mjs` takes about twice the length of the video.

### First capture, per run

| Run | Total | Model | replay.mjs | Trial | live.mjs | Model turns | replay.mjs calls |
|---|---|---|---|---|---|---|---|
| current, opus, example page, 1 | 134.9 | 45.9 | 85.7 | 1.4 | | 17 | 2 |
| current, opus, example page, 2 | 80.3 | 31.5 | 44.6 | 1.6 | | 13 | 1 |
| current, opus, tasks page, 1 | 73.6 | 34.3 | 35.8 | 1.6 | | 12 | 1 |
| current, opus, tasks page, 2 | 69.9 | 30.3 | 35.7 | 1.7 | | 12 | 1 |
| live, opus, example page, 1 | 99.0 | 46.1 | 40.4 | | 9.5 | 19 | 1 |
| live, opus, example page, 2 | 100.5 | 42.3 | 44.7 | | 11.5 | 18 | 1 |
| live, opus, tasks page, 1 | 90.3 | 42.7 | 39.8 | | 5.8 | 18 | 1 |
| live, opus, tasks page, 2 | 90.6 | 44.5 | 37.5 | | 6.5 | 19 | 1 |
| current, haiku, example page, 1 | 76.2 | 29.3 | 42.5 | 2.3 | | 9 | 1 |
| current, haiku, tasks page, 1 | 91.0 | 38.5 | 45.2 | 5.5 | | 11 | 3 |
| live, haiku, example page, 1 | 279.6 | 129.1 | 139.1 | | 8.2 | 34 | 9 |
| live, haiku, tasks page, 1 | 135.4 | 48.3 | 53.1 | | 32.6 | 17 | 2 |
| live, haiku, tasks page, 2 | 153.3 | 70.0 | 70.0 | | 10.3 | 23 | 4 |

Viewing images, reading files, and `preflight.mjs` took under 2 seconds in every run. The extra replays in the haiku `live` runs came from two gaps in early versions of `live.mjs`, both now fixed and checked by `smoke-live.sh`: an `open()` that never went to the URL, and tool calls without `await`.
