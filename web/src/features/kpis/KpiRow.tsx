import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import {
  deleteKpiMutation,
  listKpisQueryKey,
} from "../../client/@tanstack/react-query.gen";
import type { DeleteKpiError, KpiOut, MetricOut } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { nameOf } from "../metrics/metricForm";
import { EditKpiForm } from "./EditKpiForm";
import { describeKpi } from "./kpiForm";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

interface KpiRowProps {
  kpi: KpiOut;
  /** None while the list of metrics is older than the KPI's metric */
  metric: MetricOut | undefined;
}

export function KpiRow({ kpi, metric }: KpiRowProps) {
  const [mode, setMode] = useState<"view" | "edit" | "delete">("view");
  // isPending reaches the button too late for a double click
  const deleting = useRef(false);
  const queryClient = useQueryClient();
  const remove = useMutation({
    ...deleteKpiMutation(),
    // Also after a failure: it may have been deleted elsewhere, or the answer lost
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: listKpisQueryKey() });
      deleting.current = false;
    },
  });
  const failed =
    remove.isError &&
    !isMissing(remove.error) &&
    !isNotAuthenticated(remove.error);

  const metricName = metric ? nameOf(metric) : "Unknown metric";
  const title = kpi.name || metricName;
  const summary = describeKpi(kpi, metric?.unit ?? "");
  // Two KPIs can have the same name
  const label = `${title}: ${summary}`;

  function submit() {
    if (deleting.current) return;
    deleting.current = true;
    remove.mutate({ path: { kpi_id: kpi.id } });
  }

  if (mode === "edit") {
    return (
      <li className="p-4">
        <EditKpiForm
          kpi={kpi}
          metricName={metricName}
          onClose={() => {
            setMode("view");
          }}
        />
      </li>
    );
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        <p className="font-medium wrap-anywhere">{title}</p>
        <p className="text-sm wrap-anywhere text-muted">
          {kpi.name && `${metricName} · `}
          {summary}
        </p>
        {failed && (
          <p role="alert" className="text-sm text-danger">
            Could not delete the KPI. Try again.
          </p>
        )}
      </div>
      {mode === "delete" ? (
        <div
          role="group"
          aria-label={`Delete ${label}?`}
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm">Delete this KPI?</span>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={submit}
            className="rounded bg-danger px-3 py-1 text-sm text-on-danger disabled:opacity-50"
          >
            {remove.isPending ? "Deleting…" : "Yes, delete"}
          </button>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={() => {
              remove.reset();
              setMode("view");
            }}
            className={BUTTON}
          >
            Cancel
          </button>
        </div>
      ) : (
        <div className="flex gap-2">
          <button
            type="button"
            aria-label={`Edit ${label}`}
            onClick={() => {
              setMode("edit");
            }}
            className={BUTTON}
          >
            Edit
          </button>
          <button
            type="button"
            aria-label={`Delete ${label}`}
            onClick={() => {
              setMode("delete");
            }}
            className={BUTTON}
          >
            Delete
          </button>
        </div>
      )}
    </li>
  );
}

/** Deleted elsewhere: the list no longer has it. The error is whatever arrived. */
function isMissing({ detail }: Partial<DeleteKpiError>): boolean {
  return detail === "not_found";
}
