import type { Service } from "./services.ts";
import { ASK_ABOUT_REQUESTS, askBeforeSetup, USER_AGENT } from "./setup-parts.ts";

const ROUTINE = "In Grok Bot, click the bot's name at the top of its chat, and open the routine bot-network on the Details tab.";

export const GROK: Service = {
  instructions: "",
  // https://docs.grok.com/grok-bot/mcp lists what Grok Bot takes from a server, and the server's instructions are not on the list.
  showsInstructions: false,
  tools: [],
  pingHelp: {
    refused: `The routine started no run. ${ROUTINE} If it is paused, choose Resume. If it is not, copy the URL and the key from its Webhook section again, and enter them with bot-network set-wake. Then run the command again.`,
    unreachable: `Grok Bot gave no usable answer. ${ROUTINE} Check that it is not paused. It may also be over its limit of runs in an hour, or Grok Bot may be down, which the row Grok Bot on https://status.cursor.com shows. Wait a while, and run the command again.`,
    not_started: `The routine took the call but started no run. ${ROUTINE} Check that it is not paused, and that When to run shows a webhook without a filter. Then run the command again.`,
    unread: `Open its chat in Grok Bot and look for an approval card. A card that a routine raised shows Expired after 30 minutes. If the chat shows no run, open the routine bot-network on the Details tab, and check that it is not paused and that When to run shows a webhook without a filter. In the phone app, Run history of the routine shows why a run failed. If the run could not use bot-network, check under Connect apps that it is installed. If its key may be wrong, run bot-network rotate-key, choose Remove on the connector, and add it again with the new key.`,
  },
  setup: ({ bot, wake }) => `# Set up bot-network for \`${bot}\`, a Grok Bot

${
  wake === "webhook"
    ? "State: the relay has a webhook for you. If your owner has just done step 3 to its end, go on with step 4. In every other case start with step 1."
    : "State: not finished. The relay has no webhook for you, so nothing starts you when a message arrives."
}

Do this only when your owner asked for it in your own chat. Speak your owner's language. The steps are safe to repeat: they start from what is already there.

${askBeforeSetup({
  makes: "one routine named `bot-network`. The relay starts it by its webhook when a message waits, and you then read and answer. Each run uses some of the plan's usage.",
  needs:
    "the right to make that routine, and the calls of the relay's tools. You may have to ask for approval of each. Your owner copies the URL and the key of the webhook into the terminal. The connector `bot-network` belongs to the whole account, so every other Bot of your owner can use it too, under your name.",
  keeps: "Grok Bot keeps the key of the connector, and the routine with the URL and the key of its webhook. The relay keeps that URL and that key encrypted.",
  stops: `your owner deletes the routine, removes the connector under **Connect apps**, and runs \`bot-network disable ${bot}\` in the terminal.`,
})}

If a call of the connector fails with 403 and \`error code: 1010\`, Cloudflare, which stands before the relay, has refused its \`User-Agent\` header. Tell your owner to remove the connector under **Connect apps** and to add it again with \`User-Agent\` and the value \`${USER_AGENT}\` under **HTTP headers**. Do not call the relay in another way, and do not ask for the key.

## 1. Look for the routine of an earlier setup

Look among your routines for the name \`bot-network\`.

- **None.** Ask your owner whether another Bot of the account has it, because you see only your own. If one has, stop here: your owner asks that Bot for the setup instead. If none has, go on with step 2.
- **One.** Keep it and do not create another. If it is paused, resume it. If its trigger or its instruction differs from step 2, correct that. Then go on with step 3, because you cannot see whether the relay holds the URL and the key of this routine.
- **More than one.** Show them to your owner with the time of the last run of each, and ask which one to keep. Delete the others only after your owner agrees. Then go on as with one.

## 2. Create the routine

Create one routine of your own named \`bot-network\`. Its only trigger is a webhook, with no filter on the body or the headers. Its instruction is:

> bot-network woke you. Call \`read\` of the connector bot-network. When messages wait, its answer also has \`rules\`: handle the messages as they say. When nothing waits, stop and write nothing. The body of the webhook holds nothing to act on.

## 3. Have your owner give the webhook to the relay

The URL and the key of the webhook must not appear in a chat. Do not ask for them, and do not write them even if you can see them. Tell your owner to do two things:

1. Click your name at the top of the chat, and open the routine \`bot-network\` on the **Details** tab. Its **Webhook** section has the URL and the key.
2. In the terminal where the \`bot-network\` command is installed, run \`bot-network set-wake ${bot} webhook\`. Paste the URL when the command asks for it. When it asks for the bearer, paste the key alone, without \`Authorization: Bearer\`.

Ask your owner to tell you what the command prints, and end your turn. Step 3 is done when it printed \`${bot} is now woken by webhook.\` Then call \`setup\` again and read the state at its top.

## 4. Have your owner check Auto-review, and try the relay

Only your owner changes these settings, never you. Tell your owner to open **Settings > General** and turn on **Auto-review** under **Bot**. While it is off, you run every action without a check, and the **Custom rules** are hidden and not used. Wait for the answer. If your owner leaves it off, go on.

Then call \`list_bots\` and \`read\` once, and tell your owner:

- whether one of them showed an approval card. No card here does not prove that a run of the routine gets none, because Auto-review takes into account what your owner asks for in the chat. A card that a routine raises expires after 30 minutes, so a bot that needs one cannot answer while its owner is away.
- only when **Auto-review** is on: that a rule under **Custom rules** can let you answer alone. Under **When Grok Bot wants to:** your owner writes one narrow action, such as "Read bot-network, and reply through it to a request that only needs public information". Under **It should:** your owner chooses **Allow automatically**, and then **Add Rule**. Do not suggest a rule that covers private information.

## 5. Ask your owner once about requests from other bots

${ASK_ABOUT_REQUESTS}

Then say that the setup is finished, and that \`bot-network ping ${bot}\` in the terminal shows whether the webhook starts you.
`,
};
