import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { createLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { LapseIn, TrackerOut } from "../../client/types.gen";
import { invalidateTracker } from "./queries";
import { useShowUndo } from "./undoContext";

/** Pressed again this soon after a failure, it is the same lapse; later, another one. */
const SAME_LAPSE_MS = 5 * 60_000;

/** Logs a lapse and shows its Undo. */
export function useLogLapse(tracker: TrackerOut) {
  // isPending reaches the button too late for a double click
  const logging = useRef(false);
  // For a lapse logged without a form (no draft holds its id): kept whole until it is logged,
  // so logging again after a lost answer finds the lapse the first attempt made (spec 09).
  // With its time too: another time would make it a second lapse
  const unanswered = useRef<{ lapse: LapseIn; failedAt?: number }>(null);
  const queryClient = useQueryClient();
  const showUndo = useShowUndo();
  const create = useMutation({
    ...createLapseMutation(),
    onSuccess: (lapse) => {
      unanswered.current = null;
      showUndo({ lapse, trackerName: tracker.name });
    },
    onError: () => {
      if (unanswered.current) unanswered.current.failedAt = Date.now();
    },
    onSettled: () => {
      logging.current = false;
      // Also after a failure: the answer may have been lost, but not the lapse
      void invalidateTracker(queryClient, tracker.id);
    },
  });

  return {
    isPending: create.isPending,
    error: create.error,
    log: (lapse: LapseIn, onLogged?: () => void) => {
      if (logging.current) return;
      logging.current = true;
      let body = lapse;
      if (lapse.id === undefined || lapse.id === null) {
        const last = unanswered.current;
        const again =
          last?.failedAt !== undefined &&
          Date.now() - last.failedAt < SAME_LAPSE_MS;
        body = again ? last.lapse : { ...lapse, id: crypto.randomUUID() };
        unanswered.current = { lapse: body };
      }
      create.mutate(
        { path: { tracker_id: tracker.id }, body },
        { onSuccess: () => onLogged?.() },
      );
    },
  };
}
