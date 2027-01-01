import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import {
  listMetricsOptions,
  listTrackersOptions,
} from "../../client/@tanstack/react-query.gen";
import type { TrackerOut } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { NotFound } from "../../components/NotFound";
import { formatDate, formatMoment } from "../../lib/dates";
import { nameOf } from "../metrics/metricForm";
import { EditTrackerForm } from "./EditTrackerForm";
import { LapseForm } from "./LapseForm";
import { LapseList } from "./LapseList";
import { RunTimeline } from "./RunTimeline";
import { TrackerDays } from "./TrackerDays";
import { days, useTrackerStatus } from "./useTrackerStatus";

/** From the list: there is no route for one tracker. */
export function TrackerPage({ trackerId }: { trackerId: string }) {
  const trackers = useQuery(listTrackersOptions());
  const tracker = trackers.data?.find(({ id }) => id === trackerId);

  // Before the error: a failed refetch keeps the old list
  if (tracker) return <TrackerView tracker={tracker} />;
  // The old list may be from before the tracker was added
  if (trackers.isFetching) return <Loading />;
  if (trackers.isError) {
    return (
      <LoadError
        message="The tracker could not be loaded."
        onRetry={() => {
          void trackers.refetch();
        }}
      />
    );
  }
  return <NotFound />;
}

function TrackerView({ tracker }: { tracker: TrackerOut }) {
  const [editing, setEditing] = useState(false);
  const [showVoided, setShowVoided] = useState(false);

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold wrap-anywhere">
            {tracker.name}
          </h1>
          <p className="text-muted">
            Since{" "}
            <time dateTime={tracker.started_on}>
              {formatDate(tracker.started_on)}
            </time>
            {!tracker.active && " · Inactive"}
          </p>
          {tracker.craving_metric_id !== null && (
            <CravingMetric metricId={tracker.craving_metric_id} />
          )}
        </div>
        {!editing && (
          <button
            type="button"
            onClick={() => {
              setEditing(true);
            }}
            className="rounded border border-border-strong bg-surface px-3 py-1 text-sm"
          >
            Edit
          </button>
        )}
      </div>
      {editing && (
        <EditTrackerForm
          tracker={tracker}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
      <div className="mt-4">
        <TrackerDays trackerId={tracker.id} />
        <History trackerId={tracker.id} />
      </div>
      <h2 className="mt-8 text-xl font-semibold">Streaks</h2>
      <RunTimeline trackerId={tracker.id} />
      <h2 className="mt-8 text-xl font-semibold">Log a lapse</h2>
      <LapseForm tracker={tracker} />
      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Lapses</h2>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            role="switch"
            checked={showVoided}
            onChange={(event) => {
              setShowVoided(event.target.checked);
            }}
          />
          Show voided
        </label>
      </div>
      <LapseList trackerId={tracker.id} voided={false} />
      {showVoided && (
        <>
          <h3 className="mt-6 font-semibold">Voided</h3>
          <LapseList trackerId={tracker.id} voided />
        </>
      )}
    </>
  );
}

function CravingMetric({ metricId }: { metricId: string }) {
  const { data } = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );
  const metric = data?.find(({ id }) => id === metricId);
  if (!metric) return null;
  return (
    <p className="text-muted wrap-anywhere">Craving metric: {nameOf(metric)}</p>
  );
}

function History({ trackerId }: { trackerId: string }) {
  const { data } = useTrackerStatus(trackerId);
  if (!data) return null;
  return (
    <p className="text-sm text-muted">
      Longest: {days(data.longest_days)} · Lapses: {data.lapses}
      {data.last_lapse_on &&
        ` · Last: ${formatMoment(data.last_lapse_on, data.last_lapse_time)}`}
    </p>
  );
}
