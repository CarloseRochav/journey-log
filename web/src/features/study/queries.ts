import type { QueryClient } from "@tanstack/react-query";

import { listStudyTopicsQueryKey } from "../../client/@tanstack/react-query.gen";

/** After any change of a topic: both trees, with and without the archived ones. */
export function invalidateTopics(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: listStudyTopicsQueryKey() });
}
