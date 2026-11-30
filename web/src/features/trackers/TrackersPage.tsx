import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { listTrackersOptions } from "../../client/@tanstack/react-query.gen";
import type { TrackerOut } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { formatDate } from "../../lib/dates";
import { AddTrackerForm } from "./AddTrackerForm";
import { TrackerDays } from "./TrackerDays";

export function TrackersPage() {
  const trackers = useQuery(listTrackersOptions());

  return (
    <>
      <h1 className="text-2xl font-semibold">Trackers</h1>
      {/* Before the error: a failed refetch keeps the old list */}
      {trackers.data ? (
        <Lists trackers={trackers.data} />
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
    </>
  );
}

function Lists({ trackers }: { trackers: TrackerOut[] }) {
  const active = trackers.filter((tracker) => tracker.active);
  const inactive = trackers.filter((tracker) => !tracker.active);

  return (
    <>
      {active.length > 0 ? (
        <TrackerList label="Active trackers" trackers={active} />
      ) : (
        <p className="mt-4 text-stone-600">There are no active trackers.</p>
      )}
      <h2 className="mt-8 mb-4 text-xl font-semibold">Add a tracker</h2>
      <AddTrackerForm />
      {inactive.length > 0 && (
        <>
          <h2 className="mt-8 text-xl font-semibold">Inactive</h2>
          <TrackerList label="Inactive trackers" trackers={inactive} />
        </>
      )}
    </>
  );
}

interface TrackerListProps {
  label: string;
  trackers: TrackerOut[];
}

function TrackerList({ label, trackers }: TrackerListProps) {
  return (
    <ul
      aria-label={label}
      className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white"
    >
      {trackers.map(({ id, name, started_on }) => (
        <li
          key={id}
          className="flex flex-wrap items-center justify-between gap-3 p-4"
        >
          <div className="min-w-0">
            <Link
              to="/trackers/$trackerId"
              params={{ trackerId: id }}
              className="font-medium underline wrap-anywhere"
            >
              {name}
            </Link>
            <p className="text-sm text-stone-600">
              Since <time dateTime={started_on}>{formatDate(started_on)}</time>
            </p>
          </div>
          <TrackerDays trackerId={id} />
        </li>
      ))}
    </ul>
  );
}
