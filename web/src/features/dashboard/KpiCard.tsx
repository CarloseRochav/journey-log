import { useQuery } from "@tanstack/react-query";

import { getKpiStatusOptions } from "../../client/@tanstack/react-query.gen";
import type { KpiOut, KpiStatusOut, MetricOut } from "../../client/types.gen";
import { describeKpi } from "../kpis/kpiForm";
import { nameOf } from "../metrics/metricForm";
import {
  formatPeriod,
  formatValue,
  KPI_STATES,
  kpiStateOf,
  percentOf,
  unitFor,
} from "./format";
import { PartError, PartLoading } from "./PartError";
import { ProgressBar } from "./ProgressBar";

const STATE_STYLES = {
  met: "bg-green-100 text-green-900",
  not_met: "bg-amber-100 text-amber-900",
  no_data: "bg-stone-200 text-stone-700",
} satisfies Record<keyof typeof KPI_STATES, string>;

interface KpiCardProps {
  kpi: KpiOut;
  /** None while the list of metrics is older than the KPI's metric */
  metric: MetricOut | undefined;
  today: string;
}

/** The KPI in the period of today. */
export function KpiCard({ kpi, metric, today }: KpiCardProps) {
  const status = useQuery(
    // Not the API's default: the key changes with the day
    getKpiStatusOptions({ path: { kpi_id: kpi.id }, query: { at: today } }),
  );
  const metricName = metric ? nameOf(metric) : "Unknown metric";
  const unit = metric?.unit ?? "";

  return (
    <>
      <h3 className="font-medium wrap-anywhere">{kpi.name || metricName}</h3>
      <p className="text-sm wrap-anywhere text-stone-600">
        {kpi.name && `${metricName} · `}
        {describeKpi(kpi, unit)}
      </p>
      <div className="mt-2">
        {/* Before the error: a failed refetch keeps the old status */}
        {status.data ? (
          <Status status={status.data} unit={unitFor(status.data.agg, unit)} />
        ) : status.isError ? (
          <PartError
            message="The status could not be loaded."
            onRetry={() => {
              void status.refetch();
            }}
          />
        ) : (
          <PartLoading />
        )}
      </div>
    </>
  );
}

function Status({ status, unit }: { status: KpiStatusOut; unit: string }) {
  const state = kpiStateOf(status);
  const percent = percentOf(status.progress);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 wrap-anywhere">
          <span className="text-2xl">{formatValue(status.value, unit)}</span>{" "}
          <span className="text-sm text-stone-600">
            / {formatValue(status.target, unit)}
          </span>
        </p>
        <span className={`rounded px-2 py-0.5 text-sm ${STATE_STYLES[state]}`}>
          {KPI_STATES[state]}
        </span>
      </div>
      {percent !== undefined && (
        <ProgressBar label="Progress to the target" percent={percent} />
      )}
      <p className="text-sm text-stone-600">
        {formatPeriod(status.period_start, status.period_end)}
      </p>
    </div>
  );
}
