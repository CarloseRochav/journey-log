import { isDate } from "../../lib/dates";
import { checkTag, normalizeTag } from "./tags";

export interface EntriesSearch {
  from?: string | undefined;
  to?: string | undefined;
  tag?: string | undefined;
}

export function isFiltered({ from, to, tag }: EntriesSearch): boolean {
  return [from, to, tag].some((value) => value !== undefined);
}

/** Drops what the API would refuse. */
export function parseSearch(search: Record<string, unknown>): EntriesSearch {
  const { from, to } = search;
  // Undefined, not left out: the router would keep what the URL has
  return {
    from: typeof from === "string" && isDate(from) ? from : undefined,
    to: typeof to === "string" && isDate(to) ? to : undefined,
    tag: parseTag(search.tag),
  };
}

function parseTag(value: unknown): string | undefined {
  // The router reads a typed ?tag=2026 as a number
  if (!["string", "number", "boolean"].includes(typeof value)) return undefined;
  const tag = normalizeTag(String(value));
  // Postgres cannot hold NUL, and a lone surrogate cannot be in a URL
  if (tag.includes("\0") || /\p{Surrogate}/u.test(tag)) return undefined;
  return tag === "" || checkTag([], tag) ? undefined : tag;
}
