// The API's limits. Not maxLength: it silently cuts a paste, and counts UTF-16 units.

export function tooLong(text: string, max: number): string | undefined {
  return Array.from(text).length > max
    ? `Use at most ${String(max)} characters.`
    : undefined;
}

/** The number in an input. Blank is none. */
export function toNumber(text: string): number | null {
  return text.trim() === "" ? null : Number(text);
}
