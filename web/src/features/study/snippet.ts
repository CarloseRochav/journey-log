/** Where ts_headline starts and stops a match (app.study_search): never HTML. */
export const START = "\u0002";
export const STOP = "\u0003";

export interface SnippetPart {
  text: string;
  hit: boolean;
}

/**
 * A snippet as plain-text parts, the matches marked. A stray marker only switches the state, so
 * a malformed snippet still shows all its text.
 */
export function splitSnippet(snippet: string): SnippetPart[] {
  const parts: SnippetPart[] = [];
  let hit = false;
  let text = "";
  const flush = () => {
    if (text !== "") parts.push({ text, hit });
    text = "";
  };
  for (const char of snippet) {
    if (char === START || char === STOP) {
      flush();
      hit = char === START;
    } else {
      text += char;
    }
  }
  flush();
  return parts;
}
