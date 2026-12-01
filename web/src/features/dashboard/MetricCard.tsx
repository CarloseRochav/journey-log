import { useQuery } from "@tanstack/react-query";

import {
  getMetricCompareOptions,
  getMetricStreakOptions,
  getMetricSummaryOptions,
} from "../../client/@tanstack/react-query.gen";
import type {
  GetMetricCompareData,
  MetricOut,
  SummaryOut,
} from "../../client/types.gen";
import { AGGREGATIONS } from "../metrics/metricForm";
import { days } from "../trackers/useTrackerStatus";
import { formatDelta, formatValue, unitFor } from "./format";
import { PartError, PartLoading } from "./PartError";
import type { Bucket, Range } from "./search";
import { SeriesChart } from "./SeriesChart";
import type { ChartType } from "./widgets";

interface MetricCardProps {
  metric: MetricOut;
  chart: ChartType;
  range: Range;
  bucket: Bucket;
  today: string;
}

export function MetricCard({
  metric,
  chart,
  range,
  bucket,
  today,
}: MetricCardProps) {
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="min-w-0 font-medium wrap-anywhere">{metric.name}</h3>
        <Streak metricId={metric.id} />
      </div>
      <p className="text-sm wrap-anywhere text-stone-600">
        {AGGREGATIONS[metric.default_agg]} per {bucket}
        {unitFor(metric.default_agg, metric.unit) && ` · ${metric.unit}`}
      </p>
      <SeriesChart
        metric={metric}
        chart={chart}
        range={range}
        bucket={bucket}
      />
      <Summary metric={metric} range={range} />
      <dl className="mt-3 grid gap-3 border-t border-stone-200 pt-3 sm:grid-cols-2">
        {/* Both, whatever the bucket of the chart */}
        <Comparison metric={metric} bucket="week" today={today} />
        <Comparison metric={metric} bucket="month" today={today} />
      </dl>
    </>
  );
}

function Streak({ metricId }: { metricId: string }) {
  const streak = useQuery({
    ...getMetricStreakOptions({ path: { metric_id: metricId } }),
    // Its day is the API's, so at midnight no key changes
    refetchInterval: 60_000,
  });
  // Before the error: a failed refetch keeps the old streak
  if (streak.data) {
    const { current_days, longest_days } = streak.data;
    return (
      <p className="rounded bg-stone-200 px-2 py-0.5 text-sm">
        Streak: {days(current_days)} · Longest: {days(longest_days)}
      </p>
    );
  }
  if (!streak.isError) return <PartLoading />;
  return (
    <PartError
      message="The streak could not be loaded."
      onRetry={() => {
        void streak.refetch();
      }}
    />
  );
}

function Summary({ metric, range }: { metric: MetricOut; range: Range }) {
  const summary = useQuery(
    getMetricSummaryOptions({ path: { metric_id: metric.id }, query: range }),
  );
  if (summary.data) return <Strip summary={summary.data} unit={metric.unit} />;
  if (!summary.isError) return <PartLoading />;
  return (
    <PartError
      message="The summary could not be loaded."
      onRetry={() => {
        void summary.refetch();
      }}
    />
  );
}

function Strip({ summary, unit }: { summary: SummaryOut; unit: string }) {
  const items = [
    ["Average", formatValue(summary.avg, unit)],
    ["Total", formatValue(summary.total, unit)],
    ["Minimum", formatValue(summary.min, unit)],
    ["Maximum", formatValue(summary.max, unit)],
    ["Values", String(summary.samples)],
  ];
  return (
    <dl
      aria-label="Summary of the range"
      className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5"
    >
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-sm text-stone-600">{label}</dt>
          <dd className="wrap-anywhere">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface ComparisonProps {
  metric: MetricOut;
  bucket: GetMetricCompareData["query"]["bucket"];
  today: string;
}

function Comparison({ metric, bucket, today }: ComparisonProps) {
  const comparison = useQuery(
    getMetricCompareOptions({
      path: { metric_id: metric.id },
      // Not the API's default: the key changes with the day
      query: { bucket, at: today },
    }),
  );
  const unit = unitFor(metric.default_agg, metric.unit);
  const { data } = comparison;

  return (
    <div className="min-w-0">
      <dt className="text-sm text-stone-600">
        This {bucket} vs last {bucket}
      </dt>
      <dd className="wrap-anywhere">
        {data ? (
          <>
            {formatValue(data.current_value, unit)} vs{" "}
            {formatValue(data.previous_value, unit)}
            <span className="block text-sm text-stone-600">
              {formatDelta(data, unit) ?? "Nothing to compare yet"}
            </span>
          </>
        ) : comparison.isError ? (
          <PartError
            message="The comparison could not be loaded."
            onRetry={() => {
              void comparison.refetch();
            }}
          />
        ) : (
          <PartLoading />
        )}
      </dd>
    </div>
  );
}
