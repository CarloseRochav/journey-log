import type {
  CompareOut,
  KpiStatusOut,
  MetricOut,
} from "../../client/types.gen";
import { formatDate } from "../../lib/dates";
import type { Bucket } from "./search";

const NONE = "—";

/** As elsewhere in the app, every digit the API gives: a card never contradicts its state. */
export function formatValue(value: number | null, unit = ""): string {
  if (value === null) return NONE;
  return unit ? `${String(value)} ${unit}` : String(value);
}

/** A count is of values, whatever their unit. */
export function unitFor(agg: MetricOut["default_agg"], unit: string): string {
  return agg === "count" ? "" : unit;
}

/** With its sign. Undefined when one of the two periods has no value. */
export function formatDelta(
  { delta, pct_change }: Pick<CompareOut, "delta" | "pct_change">,
  unit = "",
): string | undefined {
  if (delta === null) return undefined;
  const change = `${signed(delta)}${unit && ` ${unit}`}`;
  return pct_change === null ? change : `${change} (${signed(pct_change)}%)`;
}

function signed(value: number): string {
  if (value === 0) return "0";
  return value > 0 ? `+${String(value)}` : `−${String(-value)}`;
}

export const KPI_STATES = {
  met: "Met",
  not_met: "Not met",
  no_data: "No data yet",
};

export function kpiStateOf({
  met,
}: Pick<KpiStatusOut, "met">): keyof typeof KPI_STATES {
  if (met === null) return "no_data";
  return met ? "met" : "not_met";
}

/** A whole percentage for a bar. Undefined when there is none, as with a target of 0. */
export function percentOf(progress: number | null): number | undefined {
  if (progress === null) return undefined;
  // Down: 99.6 % of a target is not all of it
  // The API gives 4 decimals; in floats, 0.29 * 100 is below 29
  return Math.floor(Math.round(Math.min(Math.max(progress, 0), 1) * 1e4) / 100);
}

const tickFormats = {
  day: new Intl.DateTimeFormat(undefined, {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
  }),
  month: new Intl.DateTimeFormat(undefined, {
    timeZone: "UTC",
    month: "short",
    year: "2-digit",
  }),
};

export function formatTick(start: string, bucket: Bucket): string {
  const format = bucket === "month" ? tickFormats.month : tickFormats.day;
  return format.format(new Date(`${start}T00:00:00Z`));
}

const monthFormat = new Intl.DateTimeFormat(undefined, {
  timeZone: "UTC",
  month: "long",
  year: "numeric",
});

export function formatBucket(start: string, bucket: Bucket): string {
  switch (bucket) {
    case "day":
      return formatDate(start);
    case "week":
      return `Week of ${formatDate(start)}`;
    case "month":
      return monthFormat.format(new Date(`${start}T00:00:00Z`));
  }
}

/** One date when both are the same. */
export function formatPeriod(start: string, end: string): string {
  return start === end
    ? formatDate(start)
    : `${formatDate(start)} – ${formatDate(end)}`;
}
