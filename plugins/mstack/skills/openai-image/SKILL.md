---
name: openai-image
description: OpenAI の画像 API で、文章から画像を作るか、手元の画像を直して、PNG で保存する。
argument-hint: "\"<prompt>\" [--image PATH]... [--aspect W:H] [--size auto|WxH] [--count N] [--out PATH] [--model ID]"
disable-model-invocation: true
---

# Images through the OpenAI Images API

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md. Never create files inside it.

Each run is billed to the account that owns the API key.

1. Run the script once, with the prompt and the flags the request asks for.

   ```
   node <skill>/scripts/openai-image.mjs "<prompt>" [--image PATH]... [--aspect W:H] [--size auto|WxH] [--count N] [--out PATH] [--model ID]
   ```

   - `<prompt>`: what to draw, or what to change in the `--image` files, in the user's words.
   - `--image`: a local .png, .jpg, .jpeg, or .webp file to edit or draw from. Repeat it for several files. Without it, the script makes a new image.
   - `--aspect`: a ratio from 1:3 to 3:1, such as 16:9. `--size` takes `auto` (the default) or an exact size such as `1536x1024`. Pass one or neither.
   - `--count`: 1 to 10 images. The default is 1.
   - `--out`: the file to write, or a folder for it. The default is `openai-image-<date>-<time>.png` in the current folder. Several images get `-1`, `-2`, and so on. The script never overwrites a file.
   - `--model`: another model. `OPENAI_IMAGE_MODEL` sets the default model; without either, the script uses `gpt-image-2.6-sunburst`.

2. Show the user each path the script printed.

If the script says there is no API key, show the user its message and stop. Never ask the user to paste the key into the chat.
