---
name: nano-banana
description: Gemini API の Nano Banana で、文章から画像を作るか、手元の画像を直して、PNG で保存する。
argument-hint: "\"<prompt>\" [--image PATH]... [--aspect W:H] [--size 1K|2K|4K|8K] [--count N] [--out PATH] [--model ID]"
disable-model-invocation: true
---

# Images through Nano Banana in the Gemini API

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md. Never create files inside it.

Each run is billed to the account that owns the API key.

1. Run the script once, with the prompt and the flags the request asks for.

   ```
   node <skill>/scripts/nano-banana.mjs "<prompt>" [--image PATH]... [--aspect W:H] [--size 1K|2K|4K|8K] [--count N] [--out PATH] [--model ID]
   ```

   - `<prompt>`: what to draw, or what to change in the `--image` files, in the user's words.
   - `--image`: a local .png, .jpg, .jpeg, or .webp file to edit or draw from. Repeat it for several files. Without it, the script makes a new image.
   - `--aspect`: a ratio such as 16:9 or 1:1. `--size`: `1K`, `2K`, `4K`, or `8K`. Without them, the model picks.
   - `--count`: 1 to 10 images, one request each. The default is 1.
   - `--out`: the file to write, or a folder for it. The default is `nano-banana-<date>-<time>.png` in the current folder. Several images get `-1`, `-2`, and so on. The script never overwrites a file.
   - `--model`: another model. `GEMINI_IMAGE_MODEL` sets the default model; without either, the script uses `gemini-nano-banana-3`.

2. Show the user each path the script printed.

If the script says there is no API key, show the user its message and stop. Never ask the user to paste the key into the chat.
