import { useQuery } from "@tanstack/react-query";

import { listEntryRevisionsOptions } from "../../client/@tanstack/react-query.gen";
import type { MetricOut } from "../../client/types.gen";
import { LoadError } from "../../components/LoadError";
import { useFormatInstant } from "../../lib/today";
import { changesOf } from "./history";

interface EntryHistoryProps {
  entryId: string;
  /** With the archived ones: their old values are in the history too */
  metrics: MetricOut[];
}

/** What was changed in the entry, newest first. Nothing when it never was. */
export function EntryHistory({ entryId, metrics }: EntryHistoryProps) {
  const revisions = useQuery(
    listEntryRevisionsOptions({ path: { entry_id: entryId } }),
  );
  const formatInstant = useFormatInstant();

  // Before the error: a failed refetch keeps the old list
  if (!revisions.data) {
    return revisions.isError ? (
      <LoadError
        message="The history could not be loaded."
        onRetry={() => {
          void revisions.refetch();
        }}
      />
    ) : null;
  }
  if (revisions.data.length === 0) return null;
  return (
    <details className="mt-6 rounded-lg border border-border bg-surface p-4">
      <summary className="cursor-pointer font-medium">
        History ({revisions.data.length})
      </summary>
      <ol
        aria-label="Changes, newest first"
        className="mt-3 divide-y divide-border"
      >
        {revisions.data.map((revision) => (
          <li key={revision.id} className="py-3">
            <time dateTime={revision.changed_at} className="text-muted">
              {formatInstant(revision.changed_at)}
            </time>
            <dl className="mt-2 flex flex-col gap-3">
              {changesOf(revision.changes, metrics).map((change) => (
                <div key={change.key}>
                  <dt className="font-medium wrap-anywhere">{change.label}</dt>
                  <Value of="Before" text={change.before} />
                  <Value of="After" text={change.after} />
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** Plain text, also of a markdown body: it shows what was typed. */
function Value({ of, text }: { of: string; text: string }) {
  return (
    <dd className="mt-1 flex gap-2">
      <span className="w-14 shrink-0 text-sm text-muted">{of}</span>
      {text ? (
        <span className="min-w-0 whitespace-pre-wrap wrap-anywhere">
          {text}
        </span>
      ) : (
        <span className="text-muted italic">empty</span>
      )}
    </dd>
  );
}
