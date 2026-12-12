import { revalidateLogic, useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  listKpisQueryKey,
  updateKpiMutation,
} from "../../client/@tanstack/react-query.gen";
import type { KpiOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { SelectField, TextField } from "../../components/formFields";
import { AGGREGATIONS } from "../metrics/metricForm";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import {
  checkKpiName,
  checkTarget,
  DIRECTIONS,
  kpiProblemOf,
  PERIODS,
  toKpiChanges,
  valuesOf,
} from "./kpiForm";

interface EditKpiFormProps {
  kpi: KpiOut;
  metricName: string;
  onClose: () => void;
}

export function EditKpiForm({ kpi, metricName, onClose }: EditKpiFormProps) {
  // As it was when the form opened: a refetch must not change what counts as edited
  const [initial] = useState(kpi);
  const [defaultValues] = useState(() => valuesOf(kpi));
  const queryClient = useQueryClient();
  const update = useMutation({
    ...updateKpiMutation(),
    onSuccess: async () => {
      draft.clear();
      // Awaited, so the row does not show the old values first
      await queryClient.invalidateQueries({ queryKey: listKpisQueryKey() });
      onClose();
    },
    onError: () => {
      // The answer may have been lost, but not the change
      void queryClient.invalidateQueries({ queryKey: listKpisQueryKey() });
    },
  });
  const form = useForm({
    defaultValues,
    // Not validators.onSubmit: leaving the field would clear its error, and the button that
    // moves up then misses the click
    validationLogic: revalidateLogic(),
    onSubmit: ({ value }) => {
      const changes = toKpiChanges(initial, value);
      if (Object.keys(changes).length === 0) {
        onClose();
        return;
      }
      update.mutate({ path: { kpi_id: initial.id }, body: changes });
    },
  });
  const draft = useDraft("kpi", initial.id, defaultValues);
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = kpiProblemOf(update.error);

  return (
    <form
      aria-label={`Edit ${initial.name || metricName}`}
      // The browser's own message for a bad target would come instead of the form's
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
    >
      {draft.offered && (
        <DraftNotice
          of="this KPI"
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
        <p className="wrap-anywhere">Metric: {metricName}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <form.Field
            name="name"
            validators={{ onDynamic: ({ value }) => checkKpiName(value) }}
          >
            {(field) => <TextField field={field} label="Name (optional)" />}
          </form.Field>
          <form.Field name="period">
            {(field) => (
              <SelectField field={field} label="Period" options={PERIODS} />
            )}
          </form.Field>
          <form.Field name="agg">
            {(field) => (
              <SelectField
                field={field}
                label="Combine values by"
                options={AGGREGATIONS}
              />
            )}
          </form.Field>
          <form.Field name="direction">
            {(field) => (
              <SelectField field={field} label="Goal" options={DIRECTIONS} />
            )}
          </form.Field>
          <form.Field
            name="target"
            validators={{ onDynamic: ({ value }) => checkTarget(value) }}
          >
            {(field) => (
              <TextField field={field} label="Target" type="number" required />
            )}
          </form.Field>
        </div>
        {problem && (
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
