import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";

import {
  deleteEntryMutation,
  getEntryQueryKey,
  getLogEntryQueryKey,
  listEntriesQueryKey,
  listEntryRevisionsQueryKey,
  listTagsQueryKey,
} from "../../client/@tanstack/react-query.gen";
import type { EntryOut, MetricOut } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { useToday } from "../../lib/today";
import { metricsOf } from "./entryForm";
import { EntryHistory } from "./EntryHistory";
import { formatValue } from "./formatValue";
import { EntryMoment } from "./EntryMoment";
import { MarkdownBody } from "../../components/MarkdownBody";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

interface EntryViewProps {
  entry: EntryOut;
  /** With the archived ones */
  metrics: MetricOut[];
  onEdit: () => void;
}

export function EntryView({ entry, metrics, onEdit }: EntryViewProps) {
  // As app.entry_update, which refuses a change on any other day
  const editable = entry.entry_date === useToday();
  const logged = metricsOf(metrics, entry).flatMap((metric) => {
    const value = entry.metrics[metric.id];
    return value === undefined ? [] : [{ metric, value }];
  });

  return (
    <article>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold wrap-anywhere">
            {entry.title || <EntryMoment entry={entry} />}
          </h1>
          {entry.title && (
            <p className="text-muted">
              <EntryMoment entry={entry} />
            </p>
          )}
          {!editable && (
            <p className="text-sm text-muted">
              Entries can be edited only on their own date.
            </p>
          )}
        </div>
        <Actions entry={entry} onEdit={editable ? onEdit : undefined} />
      </div>
      {entry.tags.length > 0 && (
        <ul aria-label="Tags" className="mt-3 flex flex-wrap gap-2 text-sm">
          {entry.tags.map((tag) => (
            <li key={tag} className="min-w-0">
              <Link
                to="/entries"
                search={{ tag }}
                className="rounded bg-subtle px-2 py-0.5 wrap-anywhere"
              >
                {tag}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {entry.body && <MarkdownBody body={entry.body} className="mt-6" />}
      {logged.length > 0 && (
        <dl
          aria-label="Metrics"
          className="mt-6 grid gap-x-6 gap-y-2 rounded-lg border border-border bg-surface p-4 sm:grid-cols-2"
        >
          {logged.map(({ metric, value }) => (
            <div key={metric.id} className="flex justify-between gap-3">
              <dt className="min-w-0 wrap-anywhere text-muted">
                {metric.name}
              </dt>
              <dd>{formatValue(metric, value)}</dd>
            </div>
          ))}
        </dl>
      )}
      <EntryHistory entryId={entry.id} metrics={metrics} />
    </article>
  );
}

interface ActionsProps {
  entry: EntryOut;
  /** Without it, there is no Edit button */
  onEdit: (() => void) | undefined;
}

function Actions({ entry, onEdit }: ActionsProps) {
  const [confirming, setConfirming] = useState(false);
  // isPending reaches the button too late for a double click
  const deleting = useRef(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const entryKey = getEntryQueryKey({ path: { entry_id: entry.id } });
  const historyKey = listEntryRevisionsQueryKey({
    path: { entry_id: entry.id },
  });
  const logKey = getLogEntryQueryKey({ query: { date: entry.entry_date } });

  const remove = useMutation({
    ...deleteEntryMutation(),
    onSuccess: () => {
      // Not refetched: the old list would show the entry until it arrives
      queryClient.removeQueries({
        queryKey: listEntriesQueryKey(),
        type: "inactive",
      });
      // It may be the quick log's: saved values must not come back as the day's
      queryClient.removeQueries({ queryKey: logKey, type: "inactive" });
      void queryClient.invalidateQueries({ queryKey: logKey });
      // A list on screen, when this page has been left while it was deleted
      void queryClient.invalidateQueries({ queryKey: listEntriesQueryKey() });
      void queryClient.invalidateQueries({ queryKey: listTagsQueryKey() });
      // When this page has been left while it was deleted
      queryClient.removeQueries({ queryKey: entryKey, type: "inactive" });
      queryClient.removeQueries({ queryKey: historyKey, type: "inactive" });
    },
    onSettled: () => {
      deleting.current = false;
    },
  });
  const failed = remove.isError && !isNotAuthenticated(remove.error);

  function submit() {
    if (deleting.current) return;
    deleting.current = true;
    remove.mutate(
      { path: { entry_id: entry.id } },
      {
        onSuccess: () => {
          void navigate({ to: "/entries", replace: true }).then(() => {
            // Only now: this page would load it again
            queryClient.removeQueries({ queryKey: entryKey });
            queryClient.removeQueries({ queryKey: historyKey });
          });
        },
        // It may have been deleted elsewhere: loading it again tells
        onError: () => {
          void queryClient.invalidateQueries({ queryKey: entryKey });
        },
      },
    );
  }

  return (
    <div className="flex flex-col items-end gap-2">
      {confirming ? (
        <div
          role="group"
          aria-label="Delete this entry?"
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm">Delete this entry?</span>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={submit}
            className="rounded bg-danger px-3 py-1 text-sm text-on-danger disabled:opacity-50"
          >
            {remove.isPending ? "Deleting…" : "Yes, delete"}
          </button>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={() => {
              remove.reset();
              setConfirming(false);
            }}
            className={BUTTON}
          >
            Cancel
          </button>
        </div>
      ) : (
        <div className="flex gap-2">
          {onEdit && (
            <button type="button" onClick={onEdit} className={BUTTON}>
              Edit
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setConfirming(true);
            }}
            className={BUTTON}
          >
            Delete
          </button>
        </div>
      )}
      {failed && (
        <p role="alert" className="text-sm text-danger">
          Could not delete the entry. Try again.
        </p>
      )}
    </div>
  );
}
