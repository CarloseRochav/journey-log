import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { getMetricSeriesOptions } from "../../client/@tanstack/react-query.gen";
import type { MetricOut, SeriesPoint } from "../../client/types.gen";
import { AGGREGATIONS } from "../metrics/metricForm";
import { formatBucket, formatTick, formatValue, unitFor } from "./format";
import { PartError, PartLoading } from "./PartError";
import type { Bucket, Range } from "./search";
import type { ChartType } from "./widgets";

// The theme's variables: SVG attributes resolve them like CSS
const SERIES = "var(--color-chart)";
const GRID = "var(--color-border)";
const TEXT = "var(--color-muted)";
const SURFACE = "var(--color-surface)";
const CURSOR = "var(--color-subtle)";

// Above this, only a point without neighbours has a dot
const MAX_DOTS = 31;

interface SeriesChartProps {
  metric: MetricOut;
  chart: ChartType;
  range: Range;
  bucket: Bucket;
}

/** A metric over the range, in its own aggregation. */
export function SeriesChart({
  metric,
  chart,
  range,
  bucket,
}: SeriesChartProps) {
  const series = useQuery(
    getMetricSeriesOptions({
      path: { metric_id: metric.id },
      query: { bucket, ...range },
    }),
  );
  const { data } = series;
  const unit = unitFor(metric.default_agg, metric.unit);

  // Before the error: a failed refetch keeps the old series
  if (data?.some(({ value }) => value !== null)) {
    const label = `${metric.name}: ${AGGREGATIONS[metric.default_agg].toLowerCase()} per ${bucket}`;
    return (
      <figure aria-label={label} className="mt-3 min-w-0">
        <div className="h-52">
          <ResponsiveContainer width="100%" height="100%">
            {plot(chart, data, bucket, unit)}
          </ResponsiveContainer>
        </div>
        <Values points={data} bucket={bucket} unit={unit} label={label} />
      </figure>
    );
  }
  if (data) {
    return <p className="mt-3 text-sm text-muted">No values in this range.</p>;
  }
  return (
    // The height of the chart, so the page does not jump
    <div className="mt-3 flex h-52 items-center justify-center">
      {series.isError ? (
        <PartError
          message="The chart could not be loaded."
          onRetry={() => {
            void series.refetch();
          }}
        />
      ) : (
        <PartLoading />
      )}
    </div>
  );
}

/** Not a component: Recharts must see the chart as the child of its container. */
function plot(
  chart: ChartType,
  points: SeriesPoint[],
  bucket: Bucket,
  unit: string,
) {
  const margin = { top: 8, right: 8, bottom: 0, left: 0 };
  const axes = (
    <>
      <CartesianGrid vertical={false} stroke={GRID} />
      <XAxis
        dataKey="bucket_start"
        tickFormatter={(start: string) => formatTick(start, bucket)}
        tick={{ fill: TEXT, fontSize: 12 }}
        tickLine={false}
        axisLine={{ stroke: GRID }}
        minTickGap={24}
      />
      <YAxis
        width="auto"
        domain={chart === "bar" ? undefined : ["auto", "auto"]}
        tick={{ fill: TEXT, fontSize: 12 }}
        tickLine={false}
        axisLine={false}
      />
      <Tooltip
        isAnimationActive={false}
        cursor={
          chart === "bar" ? { fill: CURSOR } : { stroke: TEXT, strokeWidth: 1 }
        }
        content={({ active, label }) => {
          // By the label: an empty bucket has no payload
          const point = points.find(
            ({ bucket_start }) => bucket_start === label,
          );
          if (!active || !point) return null;
          return (
            <div className="rounded border border-border-strong bg-surface px-3 py-2 text-sm shadow">
              <p className="text-muted">
                {formatBucket(point.bucket_start, bucket)}
              </p>
              <p className="font-medium">{formatValue(point.value, unit)}</p>
              <p className="text-muted">{samples(point.samples)}</p>
            </div>
          );
        }}
      />
    </>
  );

  if (chart === "bar") {
    return (
      <BarChart data={points} margin={margin}>
        {axes}
        <Bar
          dataKey="value"
          fill={SERIES}
          maxBarSize={24}
          radius={[4, 4, 0, 0]}
          isAnimationActive={false}
        />
      </BarChart>
    );
  }
  return (
    <LineChart data={points} margin={margin}>
      {axes}
      <Line
        dataKey="value"
        type="linear"
        stroke={SERIES}
        strokeWidth={2}
        // A day without a value is not a value between its neighbours
        connectNulls={false}
        dot={({ key, cx, cy, index }) =>
          hasDot(points, index) && cx !== undefined && cy !== undefined ? (
            <circle
              key={key}
              cx={cx}
              cy={cy}
              r={4}
              fill={SERIES}
              stroke={SURFACE}
              strokeWidth={2}
            />
          ) : (
            <g key={key} />
          )
        }
        activeDot={{ r: 5, fill: SERIES, stroke: SURFACE, strokeWidth: 2 }}
        isAnimationActive={false}
      />
    </LineChart>
  );
}

/** A lone point has no line, so it would not be seen. */
function hasDot(points: SeriesPoint[], index: number): boolean {
  const empty = (at: number) => (points[at]?.value ?? null) === null;
  if (empty(index)) return false;
  return points.length <= MAX_DOTS || (empty(index - 1) && empty(index + 1));
}

function samples(count: number): string {
  return count === 1 ? "1 value" : `${String(count)} values`;
}

interface ValuesProps {
  points: SeriesPoint[];
  bucket: Bucket;
  unit: string;
  label: string;
}

/** What the chart shows, as text. Rows only while open: there can be 1828. */
function Values({ points, bucket, unit, label }: ValuesProps) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="text-sm"
      onToggle={(event) => {
        setOpen(event.currentTarget.open);
      }}
    >
      <summary className="cursor-pointer text-muted">Show values</summary>
      {open && (
        // Focusable, to scroll it with the keyboard
        <div
          role="region"
          aria-label={`Values of ${label}`}
          tabIndex={0}
          className="mt-2 max-h-60 overflow-auto"
        >
          <table className="w-full text-left">
            <thead>
              <tr>
                <th scope="col">Period</th>
                <th scope="col">Value</th>
                <th scope="col">Logged</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.bucket_start} className="border-t border-border">
                  <td className="py-1">
                    {formatBucket(point.bucket_start, bucket)}
                  </td>
                  <td>{formatValue(point.value, unit)}</td>
                  <td>{point.samples}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}
