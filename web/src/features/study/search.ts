export interface TopicSearch {
  /** False only when off: on is the default, and leaves the URL clean */
  subtopics?: false | undefined;
}

export function parseTopicSearch(search: Record<string, unknown>): TopicSearch {
  // The router reads ?subtopics=false as the boolean
  const off = search.subtopics === false || search.subtopics === "false";
  return { subtopics: off ? false : undefined };
}

export interface NewNoteSearch {
  topic?: string | undefined;
}

export function parseNewNoteSearch(
  search: Record<string, unknown>,
): NewNoteSearch {
  return { topic: typeof search.topic === "string" ? search.topic : undefined };
}

export interface SearchPageSearch {
  q?: string | undefined;
}

export function parseSearchPageSearch(
  search: Record<string, unknown>,
): SearchPageSearch {
  // The router parses ?q=12 as a number
  const q = search.q;
  if (typeof q === "string") return { q };
  if (typeof q === "number") return { q: String(q) };
  return { q: undefined };
}
