import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { unvoidLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { LapseOut } from "../../client/types.gen";
import { formatDate, formatTime } from "../../lib/dates";
import { EditLapseForm } from "./EditLapseForm";
import { invalidateTracker } from "./queries";
import { trackerProblemOf } from "./trackerForm";
import { VoidLapseForm } from "./VoidLapseForm";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

export function LapseRow({ lapse }: { lapse: LapseOut }) {
  const [mode, setMode] = useState<"view" | "edit" | "void">("view");
  const queryClient = useQueryClient();
  const unvoid = useMutation({
    ...unvoidLapseMutation(),
    onSuccess: () => invalidateTracker(queryClient, lapse.tracker_id),
    // Also after a failure: the answer may have been lost, but not the change
    onError: () => {
      void invalidateTracker(queryClient, lapse.tracker_id);
    },
  });
  const problem = trackerProblemOf(unvoid.error);
  const date = formatDate(lapse.lapse_on);
  const isVoided = lapse.voided_at !== null;

  function close() {
    setMode("view");
  }

  if (mode !== "view") {
    return (
      <li className="p-4">
        {mode === "edit" ? (
          <EditLapseForm lapse={lapse} onClose={close} />
        ) : (
          <VoidLapseForm lapse={lapse} onClose={close} />
        )}
      </li>
    );
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        {lapse.lapse_time ? (
          <time dateTime={`${lapse.lapse_on}T${formatTime(lapse.lapse_time)}`}>
            {date}, {formatTime(lapse.lapse_time)}
          </time>
        ) : (
          <time dateTime={lapse.lapse_on}>{date}</time>
        )}
        {lapse.note && (
          <p className="text-sm wrap-anywhere whitespace-pre-wrap text-muted">
            {lapse.note}
          </p>
        )}
        {lapse.void_reason && (
          <p className="text-sm wrap-anywhere whitespace-pre-wrap text-muted">
            Voided: {lapse.void_reason}
          </p>
        )}
        {problem && (
          <p role="alert" className="text-sm text-danger">
            {problem.message}
          </p>
        )}
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          aria-label={`Edit the lapse of ${date}`}
          disabled={unvoid.isPending}
          onClick={() => {
            unvoid.reset();
            setMode("edit");
          }}
          className={BUTTON}
        >
          Edit
        </button>
        {isVoided ? (
          <button
            type="button"
            aria-label={`Un-void the lapse of ${date}`}
            disabled={unvoid.isPending}
            onClick={() => {
              unvoid.mutate({ path: { lapse_id: lapse.id } });
            }}
            className={BUTTON}
          >
            {unvoid.isPending ? "Un-voiding…" : "Un-void"}
          </button>
        ) : (
          <button
            type="button"
            aria-label={`Void the lapse of ${date}`}
            onClick={() => {
              setMode("void");
            }}
            className={BUTTON}
          >
            Void
          </button>
        )}
      </div>
    </li>
  );
}
