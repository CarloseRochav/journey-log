import { useQuery } from "@tanstack/react-query";

import { listRunsOptions } from "../../client/@tanstack/react-query.gen";
import type { RunOut } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { barWidth, formatDuration, runRange } from "./runs";
import { days } from "./useTrackerStatus";

/** Every run without a lapse, newest first. */
export function RunTimeline({ trackerId }: { trackerId: string }) {
  const runs = useQuery({
    ...listRunsOptions({ path: { tracker_id: trackerId } }),
    // The current run grows at midnight, and its duration each minute
    refetchInterval: 60_000,
  });

  // Before the error: a failed refetch keeps the old list
  if (runs.data) {
    if (runs.data.length === 0) {
      return <p className="mt-4 text-muted">The tracker starts later.</p>;
    }
    const longest = Math.max(...runs.data.map((run) => run.days));
    return (
      <ol
        aria-label="Streaks"
        className="mt-4 divide-y divide-border rounded-lg border border-border bg-surface"
      >
        {runs.data.map((run) => (
          <RunRow
            key={`${run.started_on}-${run.started_by ?? "start"}`}
            run={run}
            longest={longest}
          />
        ))}
      </ol>
    );
  }
  if (runs.isError) {
    return (
      <LoadError
        message="The streaks could not be loaded."
        onRetry={() => {
          void runs.refetch();
        }}
      />
    );
  }
  return <Loading />;
}

function RunRow({ run, longest }: { run: RunOut; longest: number }) {
  const duration = formatDuration(run.minutes);
  return (
    <li className="flex flex-col gap-2 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted">{runRange(run)}</p>
        <p className="flex gap-2 text-xs">
          {run.is_current && (
            <span className="rounded border border-border-strong px-2 py-0.5">
              Current
            </span>
          )}
          {run.is_longest && (
            <span className="rounded bg-primary px-2 py-0.5 text-on-primary">
              Longest
            </span>
          )}
        </p>
      </div>
      <p>
        <span className="text-lg font-semibold">{days(run.days)}</span>
        {duration && <span className="text-muted"> · {duration}</span>}
      </p>
      {/* The numbers above say it too */}
      <div aria-hidden="true" className="h-2 rounded bg-border">
        <div
          className="h-2 rounded bg-primary"
          style={{ width: `${String(barWidth(run.days, longest))}%` }}
        />
      </div>
    </li>
  );
}
