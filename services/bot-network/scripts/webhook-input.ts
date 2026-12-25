export type WebhookInput = { url: string; bearer: string };

const KEY_PREFIX = "orcawh_";
// Orca's "Copy URL" can hold the key as the last path segment: <base>/hooks/<hook id>/<key>.
const URL_WITH_KEY = /^(.*\/hooks\/wh_[A-Za-z0-9]{16})\/(orcawh_[A-Za-z0-9_-]{43})$/;

/**
 * Turns the two pasted values into a URL without a key and the key as the bearer, so the key travels
 * only in the Authorization header. Error messages never repeat what was pasted.
 */
export function parseWebhookInput(pastedUrl: string, pastedBearer: string): WebhookInput {
  const bearer = pastedBearer.trim();
  const trimmed = pastedUrl.trim();
  if (!URL.canParse(trimmed)) throw new Error("The webhook URL is not a valid URL.");
  const url = new URL(trimmed);

  const match = URL_WITH_KEY.exec(url.pathname);
  if (match !== null) {
    const [, path = "", key = ""] = match;
    if (bearer !== "" && bearer !== key) {
      throw new Error("The webhook URL holds one key and the bearer is another. Leave the bearer empty, or paste the URL without its key.");
    }
    url.pathname = path;
    return { url: url.href, bearer: key };
  }

  if (url.href.includes(KEY_PREFIX)) {
    throw new Error("The webhook URL holds an Orca key in a form this command does not know. Copy the URL from Orca again.");
  }
  if (bearer === "") {
    throw new Error("The bearer is empty and the webhook URL holds no key. Paste the bearer as well.");
  }
  return { url: url.href, bearer };
}
