import { revalidateLogic, useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import {
  createKpiMutation,
  listKpisQueryKey,
  listMetricsQueryKey,
} from "../../client/@tanstack/react-query.gen";
import type { MetricOut } from "../../client/types.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { SelectField, TextField } from "../../components/formFields";
import { AGGREGATIONS } from "../metrics/metricForm";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import {
  checkKpiName,
  checkMetric,
  checkTarget,
  DIRECTIONS,
  kpiProblemOf,
  NEW_KPI,
  PERIODS,
  toKpiIn,
} from "./kpiForm";

/** Takes the active metrics: the API refuses a KPI on an archived one. */
export function AddKpiForm({ metrics }: { metrics: MetricOut[] }) {
  // isPending reaches the button too late for a double click, which would add two
  const saving = useRef(false);
  const queryClient = useQueryClient();
  const create = useMutation({
    ...createKpiMutation(),
    onSuccess: async () => {
      draft.clear();
      form.reset();
      await queryClient.invalidateQueries({ queryKey: listKpisQueryKey() });
    },
    onError: () => {
      // The answer may have been lost, but not the KPI
      void queryClient.invalidateQueries({ queryKey: listKpisQueryKey() });
      // The metric may have been archived elsewhere
      void queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() });
    },
    onSettled: () => {
      saving.current = false;
    },
  });
  const form = useForm({
    defaultValues: NEW_KPI,
    // Not validators.onSubmit: leaving the field would clear its error, and the button that
    // moves up then misses the click
    validationLogic: revalidateLogic(),
    onSubmit: ({ value }) => {
      const body = toKpiIn(value);
      if (!body || saving.current) return;
      saving.current = true;
      // Kept first: a reload after a lost answer sends the same id again
      draft.persist(value);
      create.mutate({ body: { ...body, id: draft.clientId() } });
    },
  });
  const draft = useDraft("kpi", "new", NEW_KPI, { clientId: true });
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = kpiProblemOf(create.error);
  const options: Record<string, string> = { "": "Choose a metric" };
  for (const { id, name } of metrics) options[id] = name;

  return (
    <form
      aria-label="Add a KPI"
      // The browser's own message for a bad target would come instead of the form's
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="rounded-lg border border-border bg-surface p-4"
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
        disabled={create.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <form.Field
            name="metric_id"
            validators={{
              onDynamic: ({ value }) => checkMetric(value, metrics),
            }}
          >
            {(field) => (
              <SelectField
                field={field}
                label="Metric"
                options={options}
                error={
                  problem?.place === "metric" ? problem.message : undefined
                }
                required
              />
            )}
          </form.Field>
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
        {problem?.place === "form" && (
          <p role="alert" className="text-danger">
            {problem.message}
          </p>
        )}
        <button
          type="submit"
          className="self-start rounded bg-primary px-4 py-2 text-on-primary"
        >
          {create.isPending ? "Adding…" : "Add KPI"}
        </button>
      </fieldset>
    </form>
  );
}
