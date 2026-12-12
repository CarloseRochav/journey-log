import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { updateLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { LapseOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { TextField } from "../../components/formFields";
import { useNowTime, useToday } from "../../lib/today";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import { invalidateTracker } from "./queries";
import {
  checkNote,
  checkPastDate,
  checkPastTime,
  lapseValuesOf,
  toLapseChanges,
  trackerProblemOf,
} from "./trackerForm";

interface EditLapseFormProps {
  lapse: LapseOut;
  onClose: () => void;
}

export function EditLapseForm({ lapse, onClose }: EditLapseFormProps) {
  const today = useToday();
  const now = useNowTime();
  // As it was when the form opened: a refetch must not change what counts as edited
  const [initial] = useState(lapse);
  const [defaultValues] = useState(() => lapseValuesOf(initial));
  const queryClient = useQueryClient();
  const update = useMutation({
    ...updateLapseMutation(),
    onSuccess: async () => {
      draft.clear();
      // Awaited, so the row does not show the old values first
      await invalidateTracker(queryClient, initial.tracker_id);
      onClose();
    },
    // Also after a failure: the answer may have been lost, but not the change
    onError: () => {
      void invalidateTracker(queryClient, initial.tracker_id);
    },
  });
  const form = useForm({
    defaultValues,
    onSubmit: ({ value }) => {
      const changes = toLapseChanges(initial, value);
      if (Object.keys(changes).length === 0) {
        onClose();
        return;
      }
      update.mutate({ path: { lapse_id: initial.id }, body: changes });
    },
  });
  const draft = useDraft("lapse", initial.id, defaultValues);
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = trackerProblemOf(update.error);

  return (
    <form
      aria-label="Edit lapse"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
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
        disabled={update.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <form.Field
            name="lapse_on"
            validators={{
              onSubmit: ({ value }) =>
                checkPastDate(value, today, initial.lapse_on),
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
                  lapseValuesOf(initial),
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
        <div className="flex gap-3">
          <button
            type="submit"
            className="rounded bg-primary px-3 py-1 text-sm text-on-primary"
          >
            {update.isPending ? "Saving…" : "Save"}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border-strong bg-surface px-3 py-1 text-sm"
          >
            Cancel
          </button>
        </div>
      </fieldset>
    </form>
  );
}
