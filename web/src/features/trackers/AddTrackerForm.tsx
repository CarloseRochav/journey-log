import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import {
  createTrackerMutation,
  listTrackersQueryKey,
} from "../../client/@tanstack/react-query.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { TextField } from "../../components/formFields";
import { useToday } from "../../lib/today";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import { CravingMetricField } from "./CravingMetricField";
import { checkName, checkPastDate, trackerProblemOf } from "./trackerForm";

export function AddTrackerForm() {
  const today = useToday();
  // isPending reaches the button too late for a double click
  const saving = useRef(false);
  const queryClient = useQueryClient();
  const create = useMutation({
    ...createTrackerMutation(),
    onSuccess: async () => {
      draft.clear();
      form.reset();
      await queryClient.invalidateQueries({ queryKey: listTrackersQueryKey() });
    },
    onError: () => {
      // The answer may have been lost, but not the tracker
      void queryClient.invalidateQueries({ queryKey: listTrackersQueryKey() });
    },
    onSettled: () => {
      saving.current = false;
    },
  });
  const form = useForm({
    defaultValues: { name: "", started_on: today, craving_metric_id: "" },
    onSubmit: ({ value }) => {
      if (saving.current) return;
      saving.current = true;
      // Kept first: a reload after a lost answer sends the same id again
      draft.persist(value);
      create.mutate({
        body: {
          id: draft.clientId(),
          name: value.name.trim(),
          started_on: value.started_on,
          craving_metric_id: value.craving_metric_id || null,
        },
      });
    },
  });
  // As the form opened: what a draft is compared with
  const [opened] = useState(() => ({
    name: "",
    started_on: today,
    craving_metric_id: "",
  }));
  const draft = useDraft("tracker", "new", opened, { clientId: true });
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = trackerProblemOf(create.error);

  return (
    <form
      aria-label="Add a tracker"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="rounded-lg border border-border bg-surface p-4"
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
        disabled={create.isPending}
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
              onSubmit: ({ value }) => checkPastDate(value, today),
            }}
          >
            {(field) => (
              <TextField
                field={field}
                label="Start date"
                type="date"
                hint="It counts as day 1."
                error={problem?.place === "date" ? problem.message : undefined}
                required
              />
            )}
          </form.Field>
          <form.Field name="craving_metric_id">
            {(field) => (
              <CravingMetricField
                field={field}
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
        <button
          type="submit"
          className="self-start rounded bg-primary px-4 py-2 text-on-primary"
        >
          {create.isPending ? "Adding…" : "Add tracker"}
        </button>
      </fieldset>
    </form>
  );
}
