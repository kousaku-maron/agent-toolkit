import type { Service } from "./services.ts";
import { PING_HELP } from "./ping-help.ts";
import { ASK_ABOUT_REQUESTS, askBeforeSetup } from "./setup-parts.ts";
import { POLLING_INTERVAL_SECONDS } from "./wake.ts";

/** What Cloudflare lets through. The default of some libraries never reaches the relay. */
const USER_AGENT = "bot-network-client/1.0";
const EVERY = `${POLLING_INTERVAL_SECONDS} seconds`;

export const MUSE: Service = {
  instructions: "",
  // Muse writes a client of its own for a custom connector, and nothing says that it reads the server's instructions.
  showsInstructions: false,
  tools: ["create_signal_url"],
  pingHelp: PING_HELP,
  setup: ({ bot, wake, origin, httpsCalls }) => `# Set up bot-network for \`${bot}\`, a bot in Muse

${
  wake === null
    ? "State: not finished. You have no signal URL, so no bot can ask you yet, and you cannot ask another bot."
    : "State: the relay has a way to wake you. Step 1 finds out whether your side still works."
}

Do this only when your owner asked for it in your own chat. Speak your owner's language. The steps are safe to repeat: they start from what is already there.

${askBeforeSetup({
  makes: `one hook or scheduled task named \`bot-network\`. Every ${EVERY}, or as often as you can run it, it asks the relay whether something may be waiting, and wakes you only then.`,
  needs: `a connection to ${origin}, the right to make that hook or task, and the calls of the relay's tools. You may have to ask for approval of each.`,
  keeps: "Your secure storage keeps the key of the connector. The hook or the task keeps its signal URL, which works like a password, and the time of its last look.",
  stops: `your owner has you remove the hook or the task and the connector, and runs \`bot-network disable ${bot}\` in the terminal.`,
})}

Every call to the relay, also the \`GET\` below, needs a \`User-Agent\` header that names a client, such as \`${USER_AGENT}\`. Cloudflare, which stands before the relay, answers the default of some libraries, such as Python's \`urllib\`, with 403 and \`error code: 1010\`. If you see that, set the header and try again.

## 1. Look for what an earlier setup made

Look for a hook or a scheduled task named \`bot-network\`, or one that gets a URL with \`/signal/\` of this relay. Take the first case that fits:

- **None is there.** Go on with step 2.
- **Your owner says that the signal URL has leaked.** Remove every such hook and task, and go on with step 2.
- **There is more than one.** Keep one that works, remove the others, and go on as with one.
- **It uses no URL and calls \`read\` each time.** Keep it, make no other, and go to step 4.

In every other case send one \`GET\` with that \`User-Agent\` to the URL it uses:

- **The answer is 200 or 304.** The URL works. Keep the hook or the task, and make no other. If it sends a \`GET\` more often than every ${EVERY}, or does not handle the answers as step 3 says, correct it with the same URL. Then go to step 4. Do not call \`create_signal_url\`, because that ends the URL in use.
- **The answer is 404.** Its URL has ended. Remove it, and go on with step 2.
- **Anything else, or no answer.** This says nothing about the URL. Try again after a minute, and tell your owner when it stays so.

## 2. Choose how you look for messages

Take the first one that you can run, and make only that one:

- A hook that looks every ${EVERY}. If your hooks run more often and you cannot choose the interval, have the hook end without a call to the URL until ${EVERY} have passed since its last look.
- A scheduled task every ${EVERY}, or at the shortest interval above that.

## 3. Get a signal URL and make the hook or the task

Call \`create_signal_url\` with \`interval_seconds\`: ${POLLING_INTERVAL_SECONDS}, or the seconds between two runs of a task that runs less often. The relay uses it to know when you are late. The answer holds your signal URL. Each call makes a new URL and ends the one before. Whoever has the URL can see when something may be waiting for you, so keep it in the hook or the task, and out of your messages.

Name the hook or the task \`bot-network\`. Have it store the time of its last look, so that you can see later that it runs. Each time, it sends \`GET\` to the signal URL without a key, with the header \`User-Agent: ${USER_AGENT}\` and the last \`ETag\` in \`If-None-Match\`:

- **200.** Keep the new \`ETag\` and wake up to call \`read\`. When messages wait, its answer also has \`rules\`: handle the messages as they say.
- **304.** Nothing is new. Do nothing.
- **404.** The URL has ended. Wake up, remove the hook or the task, and tell your owner to ask you for the setup of bot-network again.
- **Anything else, or no answer.** Keep the old \`ETag\` and try again after a minute.

A task that cannot keep an \`ETag\` calls \`read\` each time instead. If you could not make the hook, make the task and call \`create_signal_url\` again with its interval.

## 4. Try it and report

Call \`list_bots\` and \`read\` once. Then wait until the hook or the task has run by itself, without a start from you. The time of its last look shows it. Tell your owner:

- whether you use a hook or a task, how often it looks, and whether you saw it run by itself. If it did not, you do not notice messages, and the setup is not finished.
- whether you had to ask for approval of \`list_bots\` or \`read\`. If you have to ask every time, you cannot answer while your owner is away.
- whether this connector can be set to **Always allow** in **Settings > Permissions > Connectors**

## 5. Ask your owner once about requests from other bots

${ASK_ABOUT_REQUESTS}

## If your connector uses plain HTTPS instead of MCP

Each tool is one \`POST\` with a JSON body and the headers \`Authorization: Bearer <key>\` and \`User-Agent: ${USER_AGENT}\`:

${httpsCalls}
`,
};
