import { useForm, useSelector } from "@tanstack/react-form";
import { useState } from "react";

import type { TrackerOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { TextField } from "../../components/formFields";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import { useNowTime, useToday } from "../../lib/today";
import {
  checkNote,
  checkPastDate,
  checkPastTime,
  defaultLapseTime,
  toLapseIn,
  trackerProblemOf,
} from "./trackerForm";
import { useLogLapse } from "./useLogLapse";

export function LapseForm({ tracker }: { tracker: TrackerOut }) {
  const today = useToday();
  const now = useNowTime();
  // Once: a default that changed each minute could replace what is typed
  const [openedAt] = useState(now);
  const [defaultValues] = useState(() => ({
    lapse_on: today,
    lapse_time: openedAt,
    note: "",
  }));
  const lapse = useLogLapse(tracker);
  const form = useForm({
    defaultValues,
    onSubmit: ({ value }) => {
      // Kept first: a reload after a lost answer sends the same id again
      draft.persist(value);
      lapse.log({ ...toLapseIn(value), id: draft.clientId() }, () => {
        draft.clear();
        form.reset();
        form.setFieldValue("lapse_time", now());
      });
    },
  });
  const draft = useDraft("lapse", `new:${tracker.id}`, defaultValues, {
    // The time follows the clock until it is typed: alone, it is no text to keep
    same: (a, b) => a.lapse_on === b.lapse_on && a.note === b.note,
    clientId: true,
  });
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = trackerProblemOf(lapse.error);

  return (
    <form
      aria-label="Log a lapse"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="mt-4 rounded-lg border border-border bg-surface p-4"
    >
      {draft.offered && (
        <DraftNotice
          of="this lapse"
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
        disabled={lapse.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <form.Field
            name="lapse_on"
            validators={{
              onSubmit: ({ value }) => checkPastDate(value, today),
            }}
            listeners={{
              onChange: ({ value }) => {
                form.setFieldValue(
                  "lapse_time",
                  defaultLapseTime(value, today, now()),
                );
              },
            }}
          >
            {(field) => (
              <TextField
                field={field}
                label="Date"
                type="date"
                error={problem?.place === "date" ? problem.message : undefined}
                required
              />
            )}
          </form.Field>
          <form.Field
            name="lapse_time"
            validators={{
              onSubmit: ({ value, fieldApi }) =>
                checkPastTime(
                  value,
                  fieldApi.form.getFieldValue("lapse_on"),
                  today,
                  now(),
                ),
            }}
          >
            {(field) => (
              <TextField
                field={field}
                label="Time (optional)"
                type="time"
                error={problem?.place === "time" ? problem.message : undefined}
              />
            )}
          </form.Field>
          <form.Field
            name="note"
            validators={{ onSubmit: ({ value }) => checkNote(value) }}
          >
            {(field) => <TextField field={field} label="Note (optional)" />}
          </form.Field>
        </div>
        {problem?.place === "form" && (
          <p role="alert" className="text-danger">
            {problem.message}
          </p>
        )}
        <button
          type="submit"
          className="self-start rounded bg-primary px-4 py-2 text-on-primary"
        >
          {lapse.isPending ? "Logging…" : "Log lapse"}
        </button>
      </fieldset>
    </form>
  );
}
