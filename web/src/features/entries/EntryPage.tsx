import { useQuery } from "@tanstack/react-query";
import { Navigate } from "@tanstack/react-router";
import { useState } from "react";

import {
  getEntryOptions,
  listMetricsOptions,
} from "../../client/@tanstack/react-query.gen";
import type { GetEntryError } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { NotFound } from "../../components/NotFound";
import { isNotAuthenticated } from "../../lib/api";
import { EntryForm } from "./EntryForm";
import { EntryView } from "./EntryView";

export function EntryPage({ entryId }: { entryId: string }) {
  const [editing, setEditing] = useState(false);
  const entry = useQuery({
    ...getEntryOptions({ path: { entry_id: entryId } }),
    retry: (failures, error) =>
      !isMissing(error) && !isNotAuthenticated(error) && failures < 3,
  });
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );

  // Not while editing: an entry deleted elsewhere must not take the typed text with it
  if (!editing && entry.isError && isMissing(entry.error)) return <NotFound />;

  // The API also takes an uppercase ID, but saving caches the entry under its own
  if (entry.data && entry.data.id !== entryId) {
    return (
      <Navigate
        to="/entries/$entryId"
        params={{ entryId: entry.data.id }}
        replace
      />
    );
  }

  // Before the error: a failed refetch keeps the old data
  if (entry.data && metrics.data) {
    return editing ? (
      <>
        <h1 className="mb-4 text-2xl font-semibold">Edit entry</h1>
        <EntryForm
          source={entry.data}
          metrics={metrics.data}
          onSaved={() => {
            setEditing(false);
          }}
          onCancel={() => {
            setEditing(false);
          }}
        />
      </>
    ) : (
      <EntryView
        entry={entry.data}
        metrics={metrics.data}
        onEdit={() => {
          setEditing(true);
        }}
      />
    );
  }
  if (entry.isError || metrics.isError) {
    return (
      <LoadError
        message="The entry could not be loaded."
        onRetry={() => {
          if (entry.isError) void entry.refetch();
          if (metrics.isError) void metrics.refetch();
        }}
      />
    );
  }
  return <Loading />;
}

/** The API answers an ID that is not a UUID with 422. The error is whatever arrived. */
function isMissing({ detail }: Partial<GetEntryError>): boolean {
  return detail === "not_found" || Array.isArray(detail);
}
