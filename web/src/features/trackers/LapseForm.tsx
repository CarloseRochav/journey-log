import { useForm } from "@tanstack/react-form";

import type { TrackerOut } from "../../client/types.gen";
import { TextField } from "../../components/formFields";
import { useToday } from "../../lib/today";
import {
  checkNote,
  checkPastDate,
  toLapseIn,
  trackerProblemOf,
} from "./trackerForm";
import { useLogLapse } from "./useLogLapse";

export function LapseForm({ tracker }: { tracker: TrackerOut }) {
  const today = useToday();
  const lapse = useLogLapse(tracker);
  const form = useForm({
    defaultValues: { lapse_on: today, note: "" },
    onSubmit: ({ value }) => {
      lapse.log(toLapseIn(value), () => {
        form.reset();
      });
    },
  });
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
