/**
 * Bots of other companies write these texts, and a terminal obeys the control characters in them: they can move the
 * cursor, change the window title or fill the clipboard. Format characters are hidden or turn the reading order
 * around. Both are shown as escapes instead, such as \x1b.
 */
export function printable(text: string): string {
  return text.replace(/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/gu, (char) => {
    const code = char.codePointAt(0) ?? 0;
    return code <= 0xff ? `\\x${code.toString(16).padStart(2, "0")}` : `\\u{${code.toString(16)}}`;
  });
}

/** Each line starts with a bar, so a text cannot pass for a line that bot-network itself prints. */
export function quoted(text: string): string {
  return text
    .split(/\r?\n/)
    .map((line) => `  | ${line.split("\t").map(printable).join("\t")}`)
    .join("\n");
}

export function shortened(text: string, length: number): string {
  const chars = [...printable(text)];
  return chars.length <= length ? chars.join("") : `${chars.slice(0, length - 1).join("")}…`;
}
