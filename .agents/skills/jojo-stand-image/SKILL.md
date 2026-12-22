---
name: jojo-stand-image
description: orca/automations/ の Automation の README に載せる hero 画像を、オーナーが決めた手描きマンガの画風で作る。シーン案を選んでもらい、OpenAI の画像 API で生成し、直しを受けて、assets/hero.webp に置いて README から参照する。
argument-hint: "<automation name>"
disable-model-invocation: true
---

# JoJo stand image

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md. `<work>` is a new folder outside the repository, such as one under your scratchpad. Each image generation is billed to the account that owns the OpenAI API key. Say so before the first run.

1. Pick the Automation, a folder under `orca/automations/`. Read its `README.md` and its `skills/*/SKILL.md` to learn what it does: what it reads, what it writes, and to whom it talks.

2. Propose two or three scenes and let the user pick one. Each scene crosses the Automation's namesake and its ability with the Automation's work. Draw the work as objects: plain paper cards with only a checkbox and a small colored label for tickets and PRs, speech bubbles with no text for chat messages, and so on.

3. Draw the figure after the Automation's namesake: match its silhouette, colors, and details as closely as you can. Ask the user for one or more reference images of the figure; use whatever they give you, and leave the decision on whether an image may be used to them. Without a reference, describe the figure in words from its name and ability. Never commit a reference image; only the generated image goes into the repository.

4. Write the scene into `<work>/prompt.txt`: the fixed part below, word for word, then one paragraph that describes the figure and the scene. Run:

   ```
   node plugins/mstack/skills/openai-image/scripts/openai-image.mjs "$(cat <work>/prompt.txt)" \
     --image <skill>/style-anchor.webp [--image <reference>] \
     --aspect 16:9 --out <work>/
   ```

   Fixed part:

   ```
   A hand-drawn manga illustration for the top of a README. The first attached image is a style sample only: match its technique exactly, and do not draw its characters, creatures, color scheme, or composition. Technique: confident black ink pen lines, fine cross-hatching for shadows, marker and watercolor fills with visible brush strokes, paper texture, a hand-drawn panel border. Background: dark navy-to-black marker strokes filling the whole panel, so the image sits well in a dark-mode README. Format: 16:9 landscape. Put all action in the lower two-thirds and leave the upper third as dark, empty space for a title. Cards are plain paper cards with only a checkbox and a small colored label pill. No readable text, letters, numbers, signatures, watermarks, or logos anywhere. Any further attached image is a reference for the figure: follow its design, silhouette, colors, and details closely, but render it in the style of the first image, not in the reference's own style.
   ```

5. Show the user each image the script wrote, in the way the chat allows, such as an inline image in an Orca chat. Rewrite only the scene paragraph to apply each change they ask for, and run step 4 again.

6. When the user approves an image, convert it to WebP with sharp from a temporary folder, without adding it to any `package.json`. Run the whole block at once from inside the repository:

   ```
   out="$(git rev-parse --show-toplevel)/orca/automations/<name>/assets/hero.webp"
   mkdir -p <work>/sharp && (cd <work>/sharp && npm init -y >/dev/null && npm install sharp@0.34.5)
   (cd <work>/sharp && node -e "require('sharp')(process.argv[1]).resize({width:1200}).webp({quality:82}).toFile(process.argv[2]).then(i=>console.log(i))" \
     <work>/<approved>.png "$out")
   ```

   Reference the file on the line after the title in both READMEs, as the other Automations do, with `![<alt>](./assets/hero.webp)`. `<alt>` is one sentence that describes the scene in this image, in English in `README.md` and in Japanese in `README.ja.md`. When you replace a hero image, rewrite both alts to match the new scene.

   Report the source PNG's size and the WebP's size in bytes.
