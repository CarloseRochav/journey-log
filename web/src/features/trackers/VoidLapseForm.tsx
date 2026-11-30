import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useState } from "react";

import { voidLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { LapseOut } from "../../client/types.gen";
import { Field } from "../../components/Field";
import { invalidateTracker } from "./queries";
import { checkReason, trackerProblemOf } from "./trackerForm";

interface VoidLapseFormProps {
  lapse: LapseOut;
  onClose: () => void;
}

export function VoidLapseForm({ lapse, onClose }: VoidLapseFormProps) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const queryClient = useQueryClient();
  const voidLapse = useMutation({
    ...voidLapseMutation(),
    // The row then leaves the list, and this form with it
    onSuccess: () => invalidateTracker(queryClient, lapse.tracker_id),
    // Also after a failure: the answer may have been lost, but not the change
    onError: () => {
      void invalidateTracker(queryClient, lapse.tracker_id);
    },
  });
  const problem = trackerProblemOf(voidLapse.error);

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = checkReason(reason);
    setError(found);
    if (found) return;
    voidLapse.mutate({
      path: { lapse_id: lapse.id },
      body: { reason: reason.trim() || null },
    });
  }

  return (
    <form aria-label="Void lapse" onSubmit={submit}>
      {/* Disabled: what is typed while it saves would be lost */}
      <fieldset
        disabled={voidLapse.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <Field
          label="Reason (optional)"
          hint="A voided lapse no longer counts. You can un-void it."
          error={error}
        >
          {(control) => (
            <input
              {...control}
              autoComplete="off"
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          )}
        </Field>
        {problem && (
          <p role="alert" className="text-sm text-red-700">
            {problem.message}
          </p>
        )}
        <div className="flex gap-3">
          <button
            type="submit"
            className="rounded bg-red-700 px-3 py-1 text-sm text-white"
          >
            {voidLapse.isPending ? "Voiding…" : "Void lapse"}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-stone-300 bg-white px-3 py-1 text-sm"
          >
            Cancel
          </button>
        </div>
      </fieldset>
    </form>
  );
}
