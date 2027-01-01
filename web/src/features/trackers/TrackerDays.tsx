import { SinceLastLapse } from "./SinceLastLapse";
import { days, useTrackerStatus } from "./useTrackerStatus";

/** The days without a lapse, up to today, and the time since the last one when known. */
export function TrackerDays({ trackerId }: { trackerId: string }) {
  const status = useTrackerStatus(trackerId);
  // Before the error: a failed refetch keeps the old count
  if (status.data) {
    return (
      <div>
        <p className="text-2xl">{days(status.data.current_days)}</p>
        <SinceLastLapse minutes={status.data.current_minutes} />
      </div>
    );
  }
  if (!status.isError) return <p className="text-muted">Loading…</p>;
  return (
    <p role="alert" className="text-sm text-danger">
      The days could not be loaded.{" "}
      <button
        type="button"
        onClick={() => {
          void status.refetch();
        }}
        className="underline"
      >
        Retry
      </button>
    </p>
  );
}
