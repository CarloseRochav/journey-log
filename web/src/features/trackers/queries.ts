import type { QueryClient } from "@tanstack/react-query";

import {
  getTrackerStatusQueryKey,
  listLapsesQueryKey,
  listRunsQueryKey,
} from "../../client/@tanstack/react-query.gen";

/** After a change of a tracker or its lapses: the count, the runs, and the lapses with the
 * voided ones. */
export async function invalidateTracker(
  queryClient: QueryClient,
  trackerId: string,
): Promise<void> {
  const options = { path: { tracker_id: trackerId } };
  await Promise.all([
    queryClient.invalidateQueries({
      queryKey: getTrackerStatusQueryKey(options),
    }),
    queryClient.invalidateQueries({ queryKey: listLapsesQueryKey(options) }),
    queryClient.invalidateQueries({ queryKey: listRunsQueryKey(options) }),
  ]);
}
