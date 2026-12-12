import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  listMetricsQueryKey,
  updateMetricMutation,
} from "../../client/@tanstack/react-query.gen";
import type { MetricOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { SelectField, TextField } from "../../components/formFields";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import {
  AGGREGATIONS,
  checkLimit,
  checkMax,
  checkName,
  checkUnit,
  problemOf,
  toMetricChanges,
  valuesOf,
} from "./metricForm";

interface EditMetricFormProps {
  metric: MetricOut;
  onClose: () => void;
}

export function EditMetricForm({ metric, onClose }: EditMetricFormProps) {
  // As it was when the form opened: a refetch must not change what counts as edited
  const [initial] = useState(metric);
  const [defaultValues] = useState(() => valuesOf(metric));
  const queryClient = useQueryClient();
  const update = useMutation({
    ...updateMetricMutation(),
    onSuccess: async () => {
      draft.clear();
      // Awaited, so the row does not show the old values first
      await queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() });
      onClose();
    },
  });
  const form = useForm({
    defaultValues,
    onSubmit: ({ value }) => {
      const changes = toMetricChanges(initial, value);
      if (Object.keys(changes).length === 0) {
        onClose();
        return;
      }
      update.mutate({ path: { metric_id: initial.id }, body: changes });
    },
  });
  const draft = useDraft("metric", initial.id, defaultValues);
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = problemOf(update.error);

  return (
    <form
      aria-label={`Edit ${initial.name}`}
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="flex flex-col gap-4"
    >
      {draft.offered && (
        <DraftNotice
          of="this metric"
          onRestore={() => {
            if (draft.offered) {
              form.reset(draft.offered, { keepDefaultValues: true });
            }
            draft.dismiss();
          }}
          onDiscard={draft.clear}
        />
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <form.Field
          name="name"
          validators={{ onSubmit: ({ value }) => checkName(value) }}
        >
          {(field) => <TextField field={field} label="Name" required />}
        </form.Field>
        <form.Field
          name="unit"
          validators={{ onSubmit: ({ value }) => checkUnit(value) }}
        >
          {(field) => <TextField field={field} label="Unit (optional)" />}
        </form.Field>
        <form.Field name="default_agg">
          {(field) => (
            <SelectField
              field={field}
              label="Combine values by"
              options={AGGREGATIONS}
            />
          )}
        </form.Field>
        {initial.kind !== "boolean" && (
          <div className="grid grid-cols-2 gap-4">
            <form.Field
              name="min"
              validators={{ onSubmit: ({ value }) => checkLimit(value) }}
            >
              {(field) => (
                <TextField field={field} label="Minimum" type="number" />
              )}
            </form.Field>
            <form.Field
              name="max"
              validators={{
                onSubmit: ({ value, fieldApi }) =>
                  checkMax(value, fieldApi.form.getFieldValue("min")),
              }}
            >
              {(field) => (
                <TextField field={field} label="Maximum" type="number" />
              )}
            </form.Field>
            {problem?.place === "range" && (
              <p role="alert" className="col-span-2 text-sm text-danger">
                {problem.message}
              </p>
            )}
          </div>
        )}
      </div>
      {problem && problem.place !== "range" && (
        <p role="alert" className="text-danger">
          {problem.message}
        </p>
      )}
      <div className="flex gap-3">
        <button
          type="submit"
          disabled={update.isPending}
          className="rounded bg-primary px-4 py-2 text-on-primary disabled:opacity-50"
        >
          {update.isPending ? "Saving…" : "Save"}
        </button>
        <button
          type="button"
          disabled={update.isPending}
          onClick={onClose}
          className="rounded border border-border-strong bg-surface px-4 py-2 disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
