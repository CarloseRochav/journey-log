import { useForm, useSelector } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  defineMetricMutation,
  listMetricsQueryKey,
} from "../../client/@tanstack/react-query.gen";
import { DraftNotice } from "../../components/DraftNotice";
import { SelectField, TextField } from "../../components/formFields";
import { useDraft, useWriteDraft } from "../../lib/drafts";
import {
  AGGREGATIONS,
  checkKey,
  checkLimit,
  checkMax,
  checkName,
  checkUnit,
  KINDS,
  NEW_METRIC,
  problemOf,
  toMetricIn,
} from "./metricForm";

export function AddMetricForm() {
  const queryClient = useQueryClient();
  const define = useMutation({
    ...defineMetricMutation(),
    onSuccess: async () => {
      draft.clear();
      form.reset();
      await queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() });
    },
  });
  const form = useForm({
    defaultValues: NEW_METRIC,
    onSubmit: ({ value }) => {
      // Kept first: a reload after a lost answer sends the same id again
      draft.persist(value);
      define.mutate({ body: { ...toMetricIn(value), id: draft.clientId() } });
    },
  });
  const draft = useDraft("metric", "new", NEW_METRIC, { clientId: true });
  const values = useSelector(form.store, (state) => state.values);
  useWriteDraft(draft, values);
  const problem = problemOf(define.error);

  return (
    <form
      aria-label="Add a metric"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="flex flex-col gap-4 rounded-lg border border-border bg-surface p-4"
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
          name="key"
          validators={{ onSubmit: ({ value }) => checkKey(value) }}
        >
          {(field) => (
            <TextField
              field={field}
              label="Key"
              hint="Such as water_intake. It cannot be changed later."
              error={problem?.place === "key" ? problem.message : undefined}
              required
            />
          )}
        </form.Field>
        <form.Field name="kind">
          {(field) => (
            <SelectField field={field} label="Kind" options={KINDS} />
          )}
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
        <form.Field
          name="unit"
          validators={{ onSubmit: ({ value }) => checkUnit(value) }}
        >
          {(field) => <TextField field={field} label="Unit (optional)" />}
        </form.Field>
        <form.Subscribe selector={(state) => state.values.kind}>
          {(kind) =>
            kind !== "boolean" && (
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
              </div>
            )
          }
        </form.Subscribe>
      </div>
      {problem && problem.place !== "key" && (
        <p role="alert" className="text-danger">
          {problem.message}
        </p>
      )}
      <button
        type="submit"
        disabled={define.isPending}
        className="self-start rounded bg-primary px-4 py-2 text-on-primary disabled:opacity-50"
      >
        {define.isPending ? "Adding…" : "Add metric"}
      </button>
    </form>
  );
}
