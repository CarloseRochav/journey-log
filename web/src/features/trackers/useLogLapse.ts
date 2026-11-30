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
  const queryClient = useQueryClient();
  const showUndo = useShowUndo();
  const create = useMutation({
    ...createLapseMutation(),
    onSuccess: (lapse) => {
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
      create.mutate(
        { path: { tracker_id: tracker.id }, body: lapse },
        { onSuccess: () => onLogged?.() },
      );
    },
  };
}
