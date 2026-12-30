import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type SubmitEvent, useRef, useState } from "react";

import {
  getEntryQueryKey,
  getLogEntryOptions,
  getLogEntryQueryKey,
  listEntriesQueryKey,
  listEntryRevisionsQueryKey,
  listMetricsOptions,
  listMetricsQueryKey,
  logEntryMutation,
} from "../../client/@tanstack/react-query.gen";
import type { EntryOut, MetricOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { LoadError, Loading } from "../../components/LoadError";
import { formatDate, isDate } from "../../lib/dates";
import { useDraft } from "../../lib/drafts";
import { meOptions } from "../../lib/me";
import { checkValue, problemOf } from "../entries/entryForm";
import { MetricField } from "../entries/MetricField";
import { changesOf, type Edits, loadedText } from "./quickLog";

interface Draft {
  date: string;
  edits: Edits;
}

/** Only the edits that are text: a stored draft is not trusted to have the form's shape. */
function textEdits(edits: Record<string, unknown>): Edits {
  return Object.fromEntries(
    Object.entries(edits).filter(
      (pair): pair is [string, string] => typeof pair[1] === "string",
    ),
  );
}

/** The active metrics of today. What is typed lies over the loaded values until it is saved. */
export function QuickLog({ today }: { today: string }) {
  const [draft, setDraftState] = useState<Draft>();
  // Kept in storage too, with its day: a reload offers it again (spec 09)
  const stored = useDraft<Draft>("quick-log", "today", {
    date: today,
    edits: {},
  });
  function setDraft(next: Draft | undefined) {
    setDraftState(next);
    if (next) stored.write(next);
    else stored.clear();
  }
  // What is typed before midnight stays with its day
  const date = draft?.date ?? today;
  const metrics = useQuery(listMetricsOptions());
  // Its own entry of the date, or null: never one written by hand (spec 13)
  const day = useQuery(getLogEntryOptions({ query: { date } }));

  return (
    <section aria-labelledby="quick-log">
      <h1 id="quick-log" className="text-2xl font-semibold">
        Quick log
      </h1>
      {stored.offered && (
        <div className="mt-4">
          <DraftNotice
            of="these values"
            onRestore={() => {
              const offered = stored.offered;
              stored.dismiss();
              if (!offered || !isDate(offered.date)) return;
              const edits = textEdits(offered.edits);
              setDraftState(
                Object.keys(edits).length > 0
                  ? { date: offered.date, edits }
                  : undefined,
              );
            }}
            onDiscard={stored.clear}
          />
        </div>
      )}
      <p className="text-muted">
        <time dateTime={date}>{formatDate(date)}</time>
      </p>
      {date !== today && (
        <div role="alert" className="mt-4 rounded bg-warning-subtle p-3">
          <p>
            It is now {formatDate(today)}. These values are for{" "}
            {formatDate(date)}.
          </p>
          <button
            type="button"
            onClick={() => {
              setDraft(undefined);
            }}
            className="mt-2 rounded border border-border-strong bg-surface px-3 py-1 text-sm"
          >
            Discard and log today
          </button>
        </div>
      )}
      {/* Before the errors: a failed refetch keeps the old data */}
      {metrics.data && day.data !== undefined ? (
        <QuickLogForm
          key={date}
          date={date}
          entry={day.data ?? undefined}
          metrics={metrics.data}
          edits={draft?.edits ?? {}}
          onEdit={(edits) => {
            setDraft(
              Object.keys(edits).length > 0 ? { date, edits } : undefined,
            );
          }}
        />
      ) : metrics.isError || day.isError ? (
        <LoadError
          message="Today's values could not be loaded."
          onRetry={() => {
            if (metrics.isError) void metrics.refetch();
            if (day.isError) void day.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
    </section>
  );
}

interface QuickLogFormProps {
  date: string;
  entry: EntryOut | undefined;
  metrics: MetricOut[];
  edits: Edits;
  onEdit: (edits: Edits) => void;
}

function QuickLogForm({
  date,
  entry,
  metrics,
  edits,
  onEdit,
}: QuickLogFormProps) {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [unchanged, setUnchanged] = useState(false);
  // isPending reaches the button too late for a double click
  const saving = useRef(false);
  const queryClient = useQueryClient();
  const currentUser = () => queryClient.getQueryData(meOptions.queryKey)?.email;
  const log = useMutation({
    ...logEntryMutation(),
    onMutate: () => ({ user: currentUser() }),
    onSuccess: async (saved, _variables, { user }) => {
      // Logging out does not stop a save: its answer must not reach the next user's cache,
      // where the day has the same key
      if (currentUser() !== user) return;
      const entryKey = getEntryQueryKey({ path: { entry_id: saved.id } });
      const dayKey = getLogEntryQueryKey({
        query: { date: saved.entry_date },
      });
      // A response that is still on its way would bring back the old values
      await Promise.all([
        queryClient.cancelQueries({ queryKey: entryKey }),
        queryClient.cancelQueries({ queryKey: dayKey }),
      ]);
      if (currentUser() !== user) return;
      queryClient.setQueryData(entryKey, saved);
      queryClient.setQueryData(dayKey, saved);
      void queryClient.invalidateQueries({
        queryKey: listEntryRevisionsQueryKey({
          path: { entry_id: saved.id },
        }),
      });
      void queryClient.invalidateQueries({ queryKey: listEntriesQueryKey() });
    },
    onError: (error) => {
      // The answer may have been lost, but not the values
      void queryClient.invalidateQueries({
        queryKey: getLogEntryQueryKey({ query: { date } }),
      });
      void queryClient.invalidateQueries({ queryKey: listEntriesQueryKey() });
      if (entry) {
        void queryClient.invalidateQueries({
          queryKey: getEntryQueryKey({ path: { entry_id: entry.id } }),
        });
      }
      if (!problemOf(error)?.metricsChanged) return;
      void queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() });
    },
    onSettled: () => {
      saving.current = false;
    },
  });
  const problem = problemOf(log.error);

  function edit(id: string, text: string) {
    const others = Object.entries(edits).filter(([key]) => key !== id);
    const edited = text === loadedText(entry, id) ? [] : [[id, text] as const];
    setUnchanged(false);
    log.reset();
    onEdit(Object.fromEntries([...others, ...edited]));
  }

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving.current) return;
    const found: Record<string, string> = {};
    for (const metric of metrics) {
      const error = checkValue(edits[metric.id] ?? "", metric);
      if (error) found[metric.id] = error;
    }
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    const changes = changesOf(edits, metrics, entry);
    // Saving nothing would create an empty entry
    if (Object.keys(changes).length === 0) {
      log.reset();
      setUnchanged(true);
      onEdit({});
      return;
    }
    setUnchanged(false);
    saving.current = true;
    log.mutate(
      { body: { entry_date: date, metrics: changes } },
      {
        onSuccess: () => {
          onEdit({});
        },
      },
    );
  }

  if (metrics.length === 0) {
    return (
      <p className="mt-4 text-muted">
        There are no active metrics.{" "}
        <Link to="/settings/metrics" className="underline">
          Add one
        </Link>
      </p>
    );
  }
  return (
    <form aria-label="Quick log" onSubmit={submit} className="mt-4">
      {/* Disabled: what is typed while it saves would be lost */}
      <fieldset
        disabled={log.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {metrics.map((metric) => (
            <MetricField
              key={metric.id}
              metric={metric}
              field={{
                state: {
                  value: edits[metric.id] ?? loadedText(entry, metric.id),
                  meta: { errors: [errors[metric.id]] },
                },
                handleChange: (text) => {
                  edit(metric.id, text);
                },
                handleBlur: () => undefined,
              }}
            />
          ))}
        </div>
        {problem && (
          <p role="alert" className="text-danger">
            {problem.message}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {log.isPending ? "Saving…" : "Save"}
          </button>
          <span role="status" className="text-muted">
            {log.isSuccess && "Saved."}
            {unchanged && "Nothing to save."}
          </span>
          {entry && (
            <Link
              to="/entries/$entryId"
              params={{ entryId: entry.id }}
              className="ml-auto underline"
            >
              Open entry
            </Link>
          )}
        </div>
      </fieldset>
    </form>
  );
}
