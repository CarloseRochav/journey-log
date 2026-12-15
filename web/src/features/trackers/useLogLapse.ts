import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { createLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { LapseIn, TrackerOut } from "../../client/types.gen";
import { invalidateTracker } from "./queries";
import { useShowUndo } from "./undoContext";

/** Logs a lapse and shows its Undo. */
export function useLogLapse(tracker: TrackerOut) {
  // isPending reaches the button too late for a double click
  const logging = useRef(false);
  // For a lapse logged without a form (no draft holds its id): kept until it is logged, so
  // logging again after a lost answer finds the lapse the first attempt made (spec 09)
  const clientId = useRef<string>(null);
  const queryClient = useQueryClient();
  const showUndo = useShowUndo();
  const create = useMutation({
    ...createLapseMutation(),
    onSuccess: (lapse) => {
      clientId.current = null;
      showUndo({ lapse, trackerName: tracker.name });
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
      clientId.current ??= crypto.randomUUID();
      create.mutate(
        {
          path: { tracker_id: tracker.id },
          body: { ...lapse, id: lapse.id ?? clientId.current },
        },
        { onSuccess: () => onLogged?.() },
      );
    },
  };
}
