import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import {
  getEntryOptions,
  listEntriesOptions,
  listEntriesQueryKey,
} from "../../client/@tanstack/react-query.gen";
import type { EntryOut, GetEntryError } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { dayOptions } from "./quickLog";

type DayEntry =
  | { state: "loading" }
  | { state: "error"; retry: () => void }
  /** Without an entry when the date has none */
  | { state: "loaded"; entry: EntryOut | undefined };

/** The entry of a date, with its values. */
export function useDayEntry(date: string): DayEntry {
  const queryClient = useQueryClient();
  const day = useQuery(listEntriesOptions(dayOptions(date)));
  const id = day.data?.items[0]?.id;
  const entry = useQuery({
    ...getEntryOptions({ path: { entry_id: id ?? "" } }),
    enabled: id !== undefined,
    retry: (failures, error) =>
      !isDeleted(error) && !isNotAuthenticated(error) && failures < 3,
  });

  // Deleted, or moved to another date, elsewhere: the list is out of date
  const deleted = entry.isError && isDeleted(entry.error);
  const gone =
    id !== undefined &&
    (deleted || (entry.data !== undefined && entry.data.entry_date !== date));
  useEffect(() => {
    if (!gone) return;
    void queryClient.invalidateQueries({
      queryKey: listEntriesQueryKey(dayOptions(date)),
    });
  }, [gone, date, queryClient]);

  // Before the errors: a failed refetch keeps the old data
  if (day.data && id === undefined)
    return { state: "loaded", entry: undefined };
  if (entry.data && !gone) return { state: "loaded", entry: entry.data };
  if (
    !day.isFetching &&
    !entry.isFetching &&
    (day.isError || entry.isError || gone)
  ) {
    return {
      state: "error",
      retry: () => {
        void day.refetch();
        if (id !== undefined) void entry.refetch();
      },
    };
  }
  return { state: "loading" };
}

/** The error is whatever arrived. */
function isDeleted({ detail }: Partial<GetEntryError>): boolean {
  return detail === "not_found";
}
