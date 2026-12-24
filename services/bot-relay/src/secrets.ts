const encoder = new TextEncoder();
const IV_BYTES = 12;

export async function sha256(text: string): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(text)));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function sameSecret(a: string, b: string): Promise<boolean> {
  const [x, y] = await Promise.all([a, b].map((text) => crypto.subtle.digest("SHA-256", encoder.encode(text))));
  return x !== undefined && y !== undefined && crypto.subtle.timingSafeEqual(x, y);
}

export function randomToken(): string {
  return toBase64Url(crypto.getRandomValues(new Uint8Array(32)));
}

export const ENCRYPTION_KEY_PATTERN = /^[A-Za-z0-9_-]{43}$/;

export function importEncryptionKey(base64Url: string): Promise<CryptoKey> {
  return crypto.subtle.importKey("raw", fromBase64Url(base64Url), "AES-GCM", false, ["encrypt", "decrypt"]);
}

/** `owner` is authenticated with the text, so one bot's sealed value cannot be opened as another's. */
export async function seal(key: CryptoKey, owner: string, text: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(IV_BYTES));
  const sealed = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: encoder.encode(owner) },
    key,
    encoder.encode(text),
  );
  return `${toBase64Url(iv)}.${toBase64Url(new Uint8Array(sealed))}`;
}

export async function open(key: CryptoKey, owner: string, sealed: string): Promise<string> {
  const [iv = "", body = ""] = sealed.split(".");
  const text = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: fromBase64Url(iv), additionalData: encoder.encode(owner) },
    key,
    fromBase64Url(body),
  );
  return new TextDecoder().decode(text);
}

function toBase64Url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

function fromBase64Url(text: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (char) => char.charCodeAt(0));
}
