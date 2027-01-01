import { Link } from "@tanstack/react-router";

import type { MetricOut, TrackerOut } from "../../client/types.gen";
import { nameOf } from "../metrics/metricForm";
import { SinceLastLapse } from "../trackers/SinceLastLapse";
import { days, useTrackerStatus } from "../trackers/useTrackerStatus";
import { percentOf } from "./format";
import { MILESTONES, milestonesOf } from "./milestones";
import { PartError, PartLoading } from "./PartError";
import { ProgressBar } from "./ProgressBar";
import type { Bucket, Range } from "./search";
import { SeriesChart } from "./SeriesChart";
import { chartOf } from "./widgets";

interface AbstinenceCardProps {
  tracker: TrackerOut;
  /** Of the tracker, maybe archived */
  cravingMetric: MetricOut | undefined;
  range: Range;
  bucket: Bucket;
}

export function AbstinenceCard({
  tracker,
  cravingMetric,
  range,
  bucket,
}: AbstinenceCardProps) {
  const status = useTrackerStatus(tracker.id);

  return (
    <>
      <h3 className="font-medium wrap-anywhere">
        <Link
          to="/trackers/$trackerId"
          params={{ trackerId: tracker.id }}
          className="underline"
        >
          {tracker.name}
        </Link>
      </h3>
      {/* Before the error: a failed refetch keeps the old count */}
      {status.data ? (
        <>
          <p className="text-2xl">{days(status.data.current_days)}</p>
          <SinceLastLapse minutes={status.data.current_minutes} />
          <p className="text-sm text-muted">
            Longest: {days(status.data.longest_days)} · Lapses:{" "}
            {status.data.lapses}
          </p>
          <MilestoneList current={status.data.current_days} />
        </>
      ) : status.isError ? (
        <PartError
          message="The days could not be loaded."
          onRetry={() => {
            void status.refetch();
          }}
        />
      ) : (
        <PartLoading />
      )}
      {cravingMetric && (
        <div className="mt-4">
          <h4 className="text-sm wrap-anywhere text-muted">
            Craving: {nameOf(cravingMetric)}
          </h4>
          <SeriesChart
            metric={cravingMetric}
            chart={chartOf(cravingMetric)}
            range={range}
            bucket={bucket}
          />
        </div>
      )}
    </>
  );
}

function MilestoneList({ current }: { current: number }) {
  const { achieved, next } = milestonesOf(current);

  return (
    <div className="mt-3 flex flex-col gap-2">
      <ul aria-label="Milestones" className="flex flex-wrap gap-1 text-sm">
        {MILESTONES.map((milestone) => {
          const reached = achieved.includes(milestone);
          return (
            <li
              key={milestone}
              className={`rounded border px-2 py-0.5 ${
                reached
                  ? "border-success-subtle bg-success-subtle text-success-text"
                  : "border-border-strong text-muted"
              }`}
            >
              {reached && <span aria-hidden="true">✓ </span>}
              {milestone}
              <span className="sr-only">
                {reached ? " days, reached" : " days, not reached"}
              </span>
            </li>
          );
        })}
      </ul>
      {next ? (
        <>
          <ProgressBar
            label={`Progress to ${days(next.days)}`}
            percent={percentOf(next.progress) ?? 0}
          />
          <p className="text-sm text-muted">
            {days(next.left)} to {days(next.days)}
          </p>
        </>
      ) : (
        <p className="text-sm text-muted">Every milestone reached.</p>
      )}
    </div>
  );
}
