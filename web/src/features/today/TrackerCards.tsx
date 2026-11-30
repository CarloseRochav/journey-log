import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { listTrackersOptions } from "../../client/@tanstack/react-query.gen";
import type { TrackerOut } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { TrackerDays } from "../trackers/TrackerDays";
import { trackerProblemOf } from "../trackers/trackerForm";
import { useLogLapse } from "../trackers/useLogLapse";

export function TrackerCards({ today }: { today: string }) {
  const trackers = useQuery(listTrackersOptions());
  const active = trackers.data?.filter((tracker) => tracker.active);

  return (
    <section aria-labelledby="trackers" className="mt-10">
      <h2 id="trackers" className="text-xl font-semibold">
        Trackers
      </h2>
      {/* Before the error: a failed refetch keeps the old list */}
      {active ? (
        active.length > 0 ? (
          <ul
            aria-label="Active trackers"
            className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white"
          >
            {active.map((tracker) => (
              <TrackerCard key={tracker.id} tracker={tracker} today={today} />
            ))}
          </ul>
        ) : (
          <p className="mt-4 text-stone-600">
            There are no active trackers.{" "}
            <Link to="/trackers" className="underline">
              Add one
            </Link>
          </p>
        )
      ) : trackers.isError ? (
        <LoadError
          message="The trackers could not be loaded."
          onRetry={() => {
            void trackers.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
    </section>
  );
}

interface TrackerCardProps {
  tracker: TrackerOut;
  today: string;
}

function TrackerCard({ tracker, today }: TrackerCardProps) {
  const lapse = useLogLapse(tracker);
  const problem = trackerProblemOf(lapse.error);

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        <Link
          to="/trackers/$trackerId"
          params={{ trackerId: tracker.id }}
          className="font-medium underline wrap-anywhere"
        >
          {tracker.name}
        </Link>
        <TrackerDays trackerId={tracker.id} />
        {problem && (
          <p role="alert" className="text-sm text-red-700">
            {problem.message}
          </p>
        )}
      </div>
      {/* For today, at once: Undo is there for a mistake */}
      <button
        type="button"
        aria-label={`Log a lapse of ${tracker.name}`}
        disabled={lapse.isPending}
        onClick={() => {
          lapse.log({ lapse_on: today });
        }}
        className="rounded border border-stone-300 bg-white px-3 py-1 text-sm disabled:opacity-50"
      >
        {lapse.isPending ? "Logging…" : "Log a lapse"}
      </button>
    </li>
  );
}
