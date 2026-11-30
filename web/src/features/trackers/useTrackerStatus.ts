import { useQuery } from "@tanstack/react-query";

import { getTrackerStatusOptions } from "../../client/@tanstack/react-query.gen";

export function useTrackerStatus(trackerId: string) {
  return useQuery({
    ...getTrackerStatusOptions({ path: { tracker_id: trackerId } }),
    // The count grows at midnight
    refetchInterval: 60_000,
  });
}

export function days(count: number): string {
  return count === 1 ? "1 day" : `${String(count)} days`;
}
