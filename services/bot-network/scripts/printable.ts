/**
 * Bots of other companies write these texts, and a terminal obeys the control characters in them: they can move the
 * cursor, change the window title or fill the clipboard. Other characters are invisible or turn the reading order
 * around. All of them are shown as escapes instead, such as \x1b. Only the U+FE0F that belongs to an emoji stays.
 */
export function printable(text: string): string {
  return text.replace(/(?!(?<=\p{Emoji})\uFE0F)[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}]/gu, (char) => {
    const code = char.codePointAt(0) ?? 0;
    return code <= 0xff ? `\\x${code.toString(16).padStart(2, "0")}` : `\\u{${code.toString(16)}}`;
  });
}

const BAR = "  | ";

/**
 * Each line starts with a bar, so a text cannot pass for a line that bot-network itself prints. The lines are cut to
 * `columns` here: where the terminal wraps a line itself, the rest of it would start without a bar.
 */
export function quoted(text: string, columns: number): string {
  return text
    .split(/\r?\n/)
    .flatMap((line) => wrapped(printable(line.replaceAll("\t", "    ")), columns - BAR.length))
    .map((line) => BAR + line)
    .join("\n");
}

function wrapped(line: string, columns: number): string[] {
  const lines = [""];
  let used = 0;
  for (const char of line) {
    // Every character outside ASCII counts as a wide one. A line that is cut too early does no harm.
    const width = char <= "~" ? 1 : 2;
    if (used > 0 && used + width > columns) {
      lines.push("");
      used = 0;
    }
    lines[lines.length - 1] += char;
    used += width;
  }
  return lines;
}

/** A request_key on one line. Its spaces are visible, so what the terminal wraps cannot pass for a line of bot-network. */
export function printableKey(key: string): string {
  return printable(key).replace(/[\p{Zs}\u2800]/gu, "␣");
}

export function shortened(text: string, length: number): string {
  const chars = [...text];
  return chars.length <= length ? text : `${chars.slice(0, length - 1).join("")}…`;
}
