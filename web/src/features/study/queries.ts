import type { QueryClient } from "@tanstack/react-query";

import {
  listStudyNotesQueryKey,
  listStudyTopicsQueryKey,
  listStudyTrashQueryKey,
  searchStudyNotesQueryKey,
} from "../../client/@tanstack/react-query.gen";

/** After any change of a topic: both trees, with and without the archived ones. */
export function invalidateTopics(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: listStudyTopicsQueryKey() });
}

/** After any change of a note: the lists, the trash, search results and the trees' counts. */
export async function invalidateNotes(queryClient: QueryClient): Promise<void> {
  // The key's first part is the function's id: any topic, any page
  const [{ _id: notes }] = listStudyNotesQueryKey({ query: { topic_id: "" } });
  const [{ _id: trash }] = listStudyTrashQueryKey();
  const [{ _id: search }] = searchStudyNotesQueryKey();
  await Promise.all([
    queryClient.invalidateQueries({
      predicate: (query) => {
        const first = query.queryKey[0] as { _id?: unknown } | undefined;
        return (
          first?._id === notes || first?._id === trash || first?._id === search
        );
      },
    }),
    invalidateTopics(queryClient),
  ]);
}
