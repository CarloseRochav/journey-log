import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useRef, useState } from "react";

import {
  createEntryMutation,
  getEntryQueryKey,
  listEntriesOptions,
  listEntriesQueryKey,
  listMetricsQueryKey,
  listTagsOptions,
  listTagsQueryKey,
  updateEntryMutation,
} from "../../client/@tanstack/react-query.gen";
import type {
  CreateEntryError,
  EntryOut,
  MetricOut,
  UpdateEntryError,
} from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { TextAreaField, TextField } from "../../components/formFields";
import { formatDate } from "../../lib/dates";
import { sameValues, useDraft, useWriteDraft } from "../../lib/drafts";
import { useNowTime, useToday } from "../../lib/today";
import {
  checkBody,
  checkDate,
  checkTime,
  checkTitle,
  checkValue,
  metricsOf,
  newEntry,
  problemOf,
  toEntryIn,
  valuesOf,
} from "./entryForm";
import { MetricField } from "./MetricField";
import { checkTag } from "./tags";
import { TagsInput } from "./TagsInput";

interface EntryFormProps {
  /** The entry to edit, or the date that a new one starts with */
  source: EntryOut | string;
  /** With the archived ones */
  metrics: MetricOut[];
  /** Only called while the form is still open */
  onSaved: (entry: EntryOut) => void;
  onCancel: () => void;
}

export function EntryForm({
  source,
  metrics: allMetrics,
  onSaved,
  onCancel,
}: EntryFormProps) {
  const today = useToday();
  const now = useNowTime();
  // As it was when the form opened: a refetch must not change what counts as edited
  const [initial] = useState(() =>
    typeof source === "string" ? undefined : source,
  );
  const [defaultValues] = useState(() =>
    typeof source === "string" ? newEntry(source, now()) : valuesOf(source),
  );
  // The time that the form filled in itself
  const clockTime = useRef(defaultValues.entry_time);
  const metrics = metricsOf(allMetrics, initial);
  const tags = useQuery(listTagsOptions());

  // isPending reaches the button too late for a double click
  const saving = useRef(false);
  const queryClient = useQueryClient();
  const handlers = {
    onSuccess: async (saved: EntryOut) => {
      draft.clear();
      const queryKey = getEntryQueryKey({ path: { entry_id: saved.id } });
      // A response that is still on its way would bring back the old entry
      await queryClient.cancelQueries({ queryKey });
      queryClient.setQueryData(queryKey, saved);
      void queryClient.invalidateQueries({ queryKey: listEntriesQueryKey() });
      void queryClient.invalidateQueries({ queryKey: listTagsQueryKey() });
    },
    onError: (error: CreateEntryError | UpdateEntryError) => {
      if (error.detail === "not_found" && initial) {
        // Deleted elsewhere: cancelling must not lead back to it
        void queryClient.invalidateQueries({
          queryKey: getEntryQueryKey({ path: { entry_id: initial.id } }),
        });
      }
      if (!problemOf(error)?.metricsChanged) return;
      void queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() });
    },
    onSettled: () => {
      saving.current = false;
    },
  };
  const create = useMutation({ ...createEntryMutation(), ...handlers });
  const update = useMutation({ ...updateEntryMutation(), ...handlers });
  const save = initial ? update : create;

  const form = useForm({
    defaultValues,
    onSubmit: ({ value }) => {
      if (saving.current) return;
      saving.current = true;
      const body = toEntryIn(value, metrics, initial);
      if (initial) {
        update.mutate(
          { path: { entry_id: initial.id }, body },
          { onSuccess: onSaved },
        );
      } else {
        // Kept first: a reload after a lost answer sends the same id again
        draft.persist(value);
        create.mutate(
          { body: { ...body, id: draft.clientId() } },
          { onSuccess: onSaved },
        );
      }
    },
  });
  const draft = useDraft("entry", initial ? initial.id : "new", defaultValues, {
    clientId: !initial,
    // The time of a new entry is the clock's until it is typed: alone, it is no text to keep
    same: (a, b) =>
      sameValues(a, initial ? b : { ...b, entry_time: a.entry_time }),
  });
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = problemOf(save.error);
  const refusedDate = save.variables?.body.entry_date;

  return (
    <form
      aria-label={initial ? "Edit entry" : "New entry"}
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
    >
      {draft.offered && (
        <DraftNotice
          of="this entry"
          onRestore={() => {
            if (draft.offered) {
              form.reset(draft.offered, { keepDefaultValues: true });
            }
            draft.dismiss();
          }}
          onDiscard={draft.clear}
        />
      )}
      {/* Disabled: what is typed while it saves would be lost */}
      <fieldset
        disabled={save.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1">
            {initial ? (
              <>
                <span>Date</span>
                <time dateTime={initial.entry_date} className="py-2">
                  {formatDate(initial.entry_date)}
                </time>
              </>
            ) : (
              <form.Field
                name="entry_date"
                validators={{ onSubmit: ({ value }) => checkDate(value) }}
                listeners={{
                  // Now is the time of an entry of today only
                  onChange: ({ value }) => {
                    // A typed time stays
                    if (form.getFieldValue("entry_time") !== clockTime.current)
                      return;
                    clockTime.current = value === today ? now() : "";
                    form.setFieldValue("entry_time", clockTime.current);
                  },
                }}
              >
                {(field) => {
                  const taken =
                    problem?.place === "date" &&
                    field.state.value === refusedDate;
                  return (
                    <>
                      <TextField
                        field={field}
                        label="Date"
                        type="date"
                        error={taken ? problem.message : undefined}
                        required
                      />
                      {taken && <EntryLink date={refusedDate} />}
                    </>
                  );
                }}
              </form.Field>
            )}
          </div>
          <form.Field
            name="entry_time"
            validators={{ onSubmit: ({ value }) => checkTime(value) }}
          >
            {(field) => (
              <TextField field={field} label="Time (optional)" type="time" />
            )}
          </form.Field>
          <form.Field
            name="title"
            validators={{ onSubmit: ({ value }) => checkTitle(value) }}
          >
            {(field) => (
              <div className="sm:col-span-2">
                <TextField field={field} label="Title (optional)" />
              </div>
            )}
          </form.Field>
        </div>
        <form.Field
          name="body"
          validators={{ onSubmit: ({ value }) => checkBody(value) }}
        >
          {(field) => <TextAreaField field={field} label="Text (optional)" />}
        </form.Field>
        <form.Field name="tags">
          {(tagsField) => (
            <form.Field
              name="newTag"
              validators={{
                onSubmit: ({ value, fieldApi }) =>
                  checkTag(fieldApi.form.getFieldValue("tags"), value),
              }}
            >
              {(newTag) => (
                <TagsInput
                  tags={tagsField}
                  newTag={newTag}
                  suggestions={tags.data ?? []}
                />
              )}
            </form.Field>
          )}
        </form.Field>
        {metrics.length > 0 && (
          <div
            role="group"
            aria-label="Metrics"
            className="grid gap-4 sm:grid-cols-2"
          >
            {metrics.map((metric) => (
              <form.Field
                key={metric.id}
                name={`metrics.${metric.id}`}
                validators={{
                  onSubmit: ({ value }) => checkValue(value ?? "", metric),
                }}
              >
                {({ state, handleChange, handleBlur }) => (
                  <MetricField
                    field={{
                      // A metric without a value is not in the form's values
                      state: { value: state.value ?? "", meta: state.meta },
                      handleChange,
                      handleBlur,
                    }}
                    metric={metric}
                  />
                )}
              </form.Field>
            ))}
          </div>
        )}
        {problem?.place === "form" && (
          <p role="alert" className="text-danger">
            {problem.message}
          </p>
        )}
        <div className="flex gap-3">
          <button
            type="submit"
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {save.isPending ? "Saving…" : "Save"}
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="rounded border border-border-strong bg-surface px-4 py-2"
          >
            Cancel
          </button>
        </div>
      </fieldset>
    </form>
  );
}

/** A link to the entry of a date, when it has one. */
function EntryLink({ date }: { date: string }) {
  const { data } = useQuery(
    listEntriesOptions({ query: { from: date, to: date, limit: 1 } }),
  );
  const id = data?.items[0]?.id;
  if (!id) return null;
  return (
    // In a new tab, so the text in the form is not lost
    <Link
      to="/entries/$entryId"
      params={{ entryId: id }}
      target="_blank"
      className="text-sm underline"
    >
      Open that entry in a new tab
    </Link>
  );
}
