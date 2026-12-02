import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { undoLapseMutation } from "../../client/@tanstack/react-query.gen";
import type { UndoLapseError } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { invalidateTracker } from "./queries";
import { type LoggedLapse, UndoContext } from "./undoContext";

// The database allows 60, so a slow request still works
const SHOWN_MS = 10_000;

/** Shows an Undo for each lapse just logged, also when its page has been left. */
export function UndoToasts({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<LoggedLapse[]>([]);
  const show = useCallback((logged: LoggedLapse) => {
    setToasts((shown) => [...shown, logged]);
  }, []);
  const close = useCallback((id: string) => {
    setToasts((shown) => shown.filter(({ lapse }) => lapse.id !== id));
  }, []);

  return (
    <UndoContext value={show}>
      {children}
      {/* Always there: a screen reader announces only what is added to it */}
      <div
        role="status"
        aria-label="Logged lapses"
        className="pointer-events-none fixed inset-x-0 bottom-0 flex flex-col items-center gap-2 p-4"
      >
        {toasts.map((logged) => (
          <Toast key={logged.lapse.id} logged={logged} onClose={close} />
        ))}
      </div>
    </UndoContext>
  );
}

interface ToastProps {
  logged: LoggedLapse;
  /** Must stay the same function: a new one starts the time again */
  onClose: (id: string) => void;
}

function Toast({ logged: { lapse, trackerName }, onClose }: ToastProps) {
  // isPending reaches the button too late for a double click
  const undoing = useRef(false);
  const queryClient = useQueryClient();
  const undo = useMutation({
    ...undoLapseMutation(),
    onSuccess: () => {
      onClose(lapse.id);
    },
    onError: (error) => {
      // Undone by a request whose answer was lost, or in another tab
      if (detailOf(error) === "not_found") onClose(lapse.id);
    },
    onSettled: () => {
      undoing.current = false;
      void invalidateTracker(queryClient, lapse.tracker_id);
    },
  });

  const { isIdle } = undo;
  useEffect(() => {
    // Not while undoing, and a message stays until it is dismissed
    if (!isIdle) return;
    const timer = setTimeout(() => {
      onClose(lapse.id);
    }, SHOWN_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [isIdle, lapse.id, onClose]);

  const expired = undo.isError && detailOf(undo.error) === "undo_expired";
  const failed = undo.isError && !isNotAuthenticated(undo.error);

  return (
    <div className="pointer-events-auto flex max-w-full flex-wrap items-center gap-3 rounded-lg bg-primary px-4 py-3 text-on-primary shadow-lg">
      <span className="min-w-0 wrap-anywhere">
        {expired ? (
          <>
            Too late to undo. You can void it on{" "}
            <Link
              to="/trackers/$trackerId"
              params={{ trackerId: lapse.tracker_id }}
              onClick={() => {
                onClose(lapse.id);
              }}
              className="underline"
            >
              the tracker&apos;s page
            </Link>
            .
          </>
        ) : failed ? (
          "Could not undo. Try again."
        ) : (
          `Lapse logged: ${trackerName}`
        )}
      </span>
      {!expired && (
        <button
          type="button"
          aria-label={`Undo the lapse of ${trackerName}`}
          disabled={undo.isPending}
          onClick={() => {
            if (undoing.current) return;
            undoing.current = true;
            undo.mutate({ path: { lapse_id: lapse.id } });
          }}
          className="rounded border border-on-primary/40 px-3 py-1 text-sm disabled:opacity-50"
        >
          {undo.isPending ? "Undoing…" : "Undo"}
        </button>
      )}
      {failed && (
        <button
          type="button"
          onClick={() => {
            onClose(lapse.id);
          }}
          className="rounded border border-on-primary/40 px-3 py-1 text-sm"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}

/** The error is whatever arrived. */
function detailOf(error: Partial<UndoLapseError>) {
  return error.detail;
}
