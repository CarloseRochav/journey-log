import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  archiveMetricMutation,
  listMetricsQueryKey,
  updateMetricMutation,
} from "../../client/@tanstack/react-query.gen";
import type { MetricOut } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { EditMetricForm } from "./EditMetricForm";
import { AGGREGATIONS, KINDS } from "./metricForm";

const BUTTON =
  "rounded border border-stone-300 bg-white px-3 py-1 text-sm disabled:opacity-50";

export function MetricRow({ metric }: { metric: MetricOut }) {
  const [editing, setEditing] = useState(false);
  const queryClient = useQueryClient();
  const archive = useMutation({
    ...archiveMetricMutation(),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() }),
  });
  const failed = archive.isError && !isNotAuthenticated(archive.error);
  const show = useMutation({
    ...updateMetricMutation(),
    // Also after a failure: the answer may have been lost, but not the change. Awaited, so the
    // switch does not show the old value first.
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: listMetricsQueryKey() }),
  });
  const showFailed = show.isError && !isNotAuthenticated(show.error);
  const shown = show.isPending
    ? show.variables.body.show_on_dashboard === true
    : metric.show_on_dashboard;

  if (editing) {
    return (
      <li className="p-4">
        <EditMetricForm
          metric={metric}
          onClose={() => {
            setEditing(false);
          }}
        />
      </li>
    );
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        <p className="font-medium break-words">{metric.name}</p>
        <p className="text-sm break-words text-stone-600">
          <code>{metric.key}</code> · {describe(metric)}
        </p>
        {failed && (
          <p role="alert" className="text-sm text-red-700">
            Could not {metric.archived ? "restore" : "archive"} the metric. Try
            again.
          </p>
        )}
        {showFailed && (
          <p role="alert" className="text-sm text-red-700">
            Could not change whether the dashboard shows the metric. Try again.
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {!metric.archived && (
          <label className="mr-2 flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              role="switch"
              aria-label={`Show on dashboard: ${metric.name}`}
              checked={shown}
              // Not disabled while it saves: that would lose the keyboard focus
              onChange={(event) => {
                if (show.isPending) return;
                show.mutate({
                  path: { metric_id: metric.id },
                  body: { show_on_dashboard: event.target.checked },
                });
              }}
            />
            Show on dashboard
          </label>
        )}
        {!metric.archived && (
          <button
            type="button"
            aria-label={`Edit ${metric.name}`}
            disabled={archive.isPending}
            onClick={() => {
              setEditing(true);
            }}
            className={BUTTON}
          >
            Edit
          </button>
        )}
        <button
          type="button"
          aria-label={`${metric.archived ? "Restore" : "Archive"} ${metric.name}`}
          disabled={archive.isPending}
          onClick={() => {
            archive.mutate({
              path: { metric_id: metric.id },
              body: { archived: !metric.archived },
            });
          }}
          className={BUTTON}
        >
          {metric.archived ? "Restore" : "Archive"}
        </button>
      </div>
    </li>
  );
}

function describe({ kind, unit, min, max, default_agg }: MetricOut): string {
  const parts: string[] = [KINDS[kind]];
  if (kind !== "boolean") {
    const range = describeRange(min, max);
    if (range) parts.push(range);
  }
  if (unit) parts.push(unit);
  parts.push(AGGREGATIONS[default_agg].toLowerCase());
  return parts.join(" · ");
}

function describeRange(min: number | null, max: number | null): string {
  if (min !== null && max !== null) return `${String(min)} to ${String(max)}`;
  if (min !== null) return `from ${String(min)}`;
  if (max !== null) return `up to ${String(max)}`;
  return "";
}
