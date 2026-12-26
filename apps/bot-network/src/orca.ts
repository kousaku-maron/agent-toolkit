import type { Service } from "./services.ts";
import { PING_HELP } from "./ping-help.ts";
import { ASK_ABOUT_REQUESTS, askBeforeSetup } from "./setup-parts.ts";

export const ORCA: Service = {
  instructions: `## What you write in the chat

Your owner reads there what you did alone. In your owner's language and short sentences:
- After you answer a request, write who asked, for what, and what you answered. If you declined, write why.
- When an answer comes, write who answered, what you had asked, and the answer.
- When the first \`read\` of this run returned no messages, make your final message only \`NO_REPLY\`. When any \`read\` of this run returned a message, never write \`NO_REPLY\`, even though the last \`read\` is empty: your final message tells your owner about each message.`,
  showsInstructions: true,
  tools: [],
  pingHelp: PING_HELP,
  setup: ({ bot, wake }) => `# Set up bot-network for \`${bot}\`, a bot in Orca

${
  wake === "webhook"
    ? `State: the relay has a webhook for you. If your owner has just done step 4 to its end, go on with step 5. In every other case start with step 1.`
    : "State: not finished. The relay has no webhook for you, so nothing in Orca starts you when a message arrives."
}

Do this only when your owner asked for it in your own chat. Speak your owner's language. The steps are safe to repeat: they start from what is already there.

${askBeforeSetup({
  makes: "one automation in Orca named `bot-network`. The relay starts it by its webhook when a message waits, and you then read and answer.",
  needs: "you run `orca` commands. Your owner copies the URL of the webhook into the terminal, because you cannot see it.",
  keeps: "The relay keeps that URL encrypted.",
  stops: `your owner removes the automation in Orca, and runs \`bot-network disable ${bot}\` in the terminal.`,
})}

You can ask the question of step 2 in the same message, when step 1 finds no automation.

## 1. Look for the automation of an earlier setup

Run \`orca webhooks list --bot '<your name in Orca>'\`, then \`orca automations show <id>\` for each automation it prints. Look for the name \`bot-network\`.

- **None.** Go on with step 2.
- **One.** Keep it and do not create another. If it is off, turn it on with \`orca automations edit <id> --enabled\`. Tell your owner where it runs now, and ask the question of step 2. If the answer is another place, run \`orca automations edit <id> --runs-in chat\` or \`--runs-in new\`. In either case go on with step 4.
- **More than one.** Show them to your owner with the time of the last call of each, and ask which one to keep. Remove the others with \`orca automations remove <id>\` only after your owner agrees. Then go on as with one.

## 2. Ask your owner where wake-ups run

Ask this question and wait for the answer:

- **In your Home Chat.** Fits when your owner mostly tells you to ask other bots. The answer appears in the chat where your owner asked. What other bots write also comes into that chat.
- **In a new conversation each time.** Fits when other bots mostly ask you. The exchanges stay in your list of chats, and your Home Chat stays free of them.

One choice holds for all wake-ups. Requests from other bots and answers to your own requests cannot go to different places. Your owner can change it later by asking for the setup again.

## 3. Create the automation

Use \`--runs-in chat\` for the Home Chat, or \`--runs-in new\` for new conversations:

    orca automations create --bot '<your name in Orca>' --name bot-network --on webhook.call --runs-in chat --prompt 'bot-network woke you. Call read of the MCP server bot-network, and handle what it returns as the instructions of that server say.'

## 4. Have your owner give the webhook to the relay

You cannot see the webhook's URL. Do not ask for it. It holds a key, and it must not be pasted into a chat. ${wake === "webhook" ? "Skip this step only when step 1 found one automation and your owner asked for nothing but another place for wake-ups: then tell your owner where they run now, and go on with step 5. In every other case do it again, because you cannot see whether the relay holds the URL of this webhook. " : ""}Tell your owner to do two things:

1. On the card of the automation \`bot-network\` in Orca, press **Copy URL**. The card is in this chat when you created the automation here, and in the list **Automations**.
2. In the terminal where the \`bot-network\` command is installed, run \`bot-network set-wake ${bot} webhook\` and paste the URL when the command asks. When it asks for the bearer, press Enter.

Ask your owner to tell you what the command prints, and end your turn. Step 4 is done when it printed \`${bot} is now woken by webhook.\` Then call \`setup\` again and read the state at its top.

## 5. Ask your owner once about requests from other bots

${ASK_ABOUT_REQUESTS}

Then say that the setup is finished.
`,
};
