import { days, useTrackerStatus } from "./useTrackerStatus";

/** The days without a lapse, up to today. */
export function TrackerDays({ trackerId }: { trackerId: string }) {
  const status = useTrackerStatus(trackerId);
  // Before the error: a failed refetch keeps the old count
  if (status.data) {
    return <p className="text-2xl">{days(status.data.current_days)}</p>;
  }
  if (!status.isError) return <p className="text-stone-600">Loading…</p>;
  return (
    <p role="alert" className="text-sm text-red-700">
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
