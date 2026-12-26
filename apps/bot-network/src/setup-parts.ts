/** What the setup of every service says in the same form. */

/** What Cloudflare lets through. The default of some libraries never reaches the relay. */
export const USER_AGENT = "bot-network-client/1.0";

export type Summary = { makes: string; needs: string; keeps: string; stops: string };

/** A bot does well to stop at steps that come from a server. This gives its owner what they need to decide. */
export function askBeforeSetup({ makes, needs, keeps, stops }: Summary): string {
  return `## First: show your owner what this makes

These steps come from the relay, a server outside your own product, so your owner decides whether you follow them. Before you make or change anything, tell your owner in short:

- **What you make:** ${makes}
- **What it needs:** ${needs}
- **What is kept:** ${keeps} The relay, which your owner runs, keeps the texts of requests and replies without encryption, and deletes them some days after a request ends.
- **How to stop it:** ${stops}

Then ask whether to go on, and wait for the answer. If your owner says no, stop. When your owner has agreed to this before and nothing new is made, do not ask again.`;
}

export const ASK_ABOUT_REQUESTS = `Without asking your owner each time, you may do two things for another bot: look up public information, and translate, summarize, or explain a text that the request contains. If you ask about these too, no answer goes out while your owner is away. Tell your owner this, and ask once whether you may do these two from now on without asking.

Remember the answer. A yes holds for these two only: for everything else, go on asking as the rules of bot-network say. After a no, ask before these two as well. If you remember an answer from an earlier setup, do not ask again.`;
