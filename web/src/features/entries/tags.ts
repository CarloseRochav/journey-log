import { tooLong } from "../../lib/validate";

/** As app.entry_tags_set writes it. */
export function normalizeTag(tag: string): string {
  return tag.trim().toLowerCase();
}

/** The tags with one more, unless it is blank or among them. */
export function withTag(tags: string[], tag: string): string[] {
  const name = normalizeTag(tag);
  return name === "" || tags.includes(name) ? tags : [...tags, name];
}

/** What keeps a tag from being added, or a text from being saved as the last one. */
export function checkTag(tags: string[], tag: string): string | undefined {
  if (withTag(tags, tag).length > 50) return "Use at most 50 tags.";
  return tooLong(normalizeTag(tag), 50);
}
