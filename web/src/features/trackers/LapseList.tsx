import { useQuery } from "@tanstack/react-query";

import { listLapsesOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { LapseRow } from "./LapseRow";

interface LapseListProps {
  trackerId: string;
  voided: boolean;
}

export function LapseList({ trackerId, voided }: LapseListProps) {
  const lapses = useQuery(
    listLapsesOptions({ path: { tracker_id: trackerId }, query: { voided } }),
  );

  // Before the error: a failed refetch keeps the old list
  if (lapses.data) {
    return lapses.data.length > 0 ? (
      <ul
        aria-label={voided ? "Voided lapses" : "Lapses"}
        className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white"
      >
        {lapses.data.map((lapse) => (
          <LapseRow key={lapse.id} lapse={lapse} />
        ))}
      </ul>
    ) : (
      <p className="mt-4 text-stone-600">
        {voided ? "There are no voided lapses." : "There are no lapses."}
      </p>
    );
  }
  if (lapses.isError) {
    return (
      <LoadError
        message="The lapses could not be loaded."
        onRetry={() => {
          void lapses.refetch();
        }}
      />
    );
  }
  return <Loading />;
}
