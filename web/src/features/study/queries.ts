import type { QueryClient } from "@tanstack/react-query";

import {
  getStudyLogQueryKey,
  getStudyStreakQueryKey,
  getStudyWeekTotalsQueryKey,
  listStudyNotesQueryKey,
  listStudyTopicsQueryKey,
  listStudyTrashQueryKey,
  searchStudyNotesQueryKey,
} from "../../client/@tanstack/react-query.gen";

/** After any change of a topic: both trees, with and without the archived ones. */
export function invalidateTopics(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: listStudyTopicsQueryKey() });
}

/**
 * After any change of a note: the lists, the trash, search results, the log and its stats, and
 * the trees' counts.
 */
export async function invalidateNotes(queryClient: QueryClient): Promise<void> {
  // The key's first part is the function's id: any topic, any page, any range
  const range = { query: { from: "", to: "" } };
  const ids = new Set<unknown>([
    listStudyNotesQueryKey({ query: { topic_id: "" } })[0]._id,
    listStudyTrashQueryKey()[0]._id,
    searchStudyNotesQueryKey()[0]._id,
    getStudyLogQueryKey(range)[0]._id,
    getStudyWeekTotalsQueryKey(range)[0]._id,
    getStudyStreakQueryKey()[0]._id,
  ]);
  await Promise.all([
    queryClient.invalidateQueries({
      predicate: (query) => {
        const first = query.queryKey[0] as { _id?: unknown } | undefined;
        return ids.has(first?._id);
      },
    }),
    invalidateTopics(queryClient),
  ]);
}
