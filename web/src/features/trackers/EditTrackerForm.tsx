import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  listTrackersQueryKey,
  updateTrackerMutation,
} from "../../client/@tanstack/react-query.gen";
import type { TrackerOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { SelectField, TextField } from "../../components/formFields";
import { useToday } from "../../lib/today";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import { CravingMetricField } from "./CravingMetricField";
import { invalidateTracker } from "./queries";
import {
  checkName,
  checkPastDate,
  STATES,
  toTrackerChanges,
  trackerProblemOf,
  trackerValuesOf,
} from "./trackerForm";

interface EditTrackerFormProps {
  tracker: TrackerOut;
  onClose: () => void;
}

export function EditTrackerForm({ tracker, onClose }: EditTrackerFormProps) {
  const today = useToday();
  // As it was when the form opened: a refetch must not change what counts as edited
  const [initial] = useState(tracker);
  const [defaultValues] = useState(() => trackerValuesOf(tracker));
  const queryClient = useQueryClient();
  const update = useMutation({
    ...updateTrackerMutation(),
    onSuccess: async () => {
      draft.clear();
      // Awaited, so the page does not show the old values first
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: listTrackersQueryKey() }),
        invalidateTracker(queryClient, initial.id),
      ]);
      onClose();
    },
    // Also after a failure: the answer may have been lost, but not the change
    onError: () => {
      void queryClient.invalidateQueries({ queryKey: listTrackersQueryKey() });
      void invalidateTracker(queryClient, initial.id);
    },
  });
  const form = useForm({
    defaultValues,
    onSubmit: ({ value }) => {
      const changes = toTrackerChanges(initial, value);
      if (Object.keys(changes).length === 0) {
        onClose();
        return;
      }
      update.mutate({ path: { tracker_id: initial.id }, body: changes });
    },
  });
  const draft = useDraft("tracker", initial.id, defaultValues);
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = trackerProblemOf(update.error);

  return (
    <form
      aria-label="Edit tracker"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="mt-4 rounded-lg border border-border bg-surface p-4"
    >
      {draft.offered && (
        <DraftNotice
          of="this tracker"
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
            name="name"
            validators={{ onSubmit: ({ value }) => checkName(value) }}
          >
            {(field) => (
              <TextField
                field={field}
                label="Name"
                error={problem?.place === "name" ? problem.message : undefined}
                required
              />
            )}
          </form.Field>
          <form.Field
            name="started_on"
            validators={{
              onSubmit: ({ value }) =>
                checkPastDate(value, today, initial.started_on),
            }}
          >
            {(field) => (
              <TextField
                field={field}
                label="Start date"
                type="date"
                error={problem?.place === "date" ? problem.message : undefined}
                required
              />
            )}
          </form.Field>
          <form.Field name="state">
            {(field) => (
              <SelectField field={field} label="State" options={STATES} />
            )}
          </form.Field>
          <form.Field name="craving_metric_id">
            {(field) => (
              <CravingMetricField
                field={field}
                linkedId={initial.craving_metric_id}
                error={
                  problem?.place === "craving" ? problem.message : undefined
                }
              />
            )}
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
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {update.isPending ? "Saving…" : "Save"}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border-strong bg-surface px-4 py-2"
          >
            Cancel
          </button>
        </div>
      </fieldset>
    </form>
  );
}
