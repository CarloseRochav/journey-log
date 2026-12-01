import type { GetMetricSeriesData } from "../../client/types.gen";
import { addDays, daysBetween, isDate } from "../../lib/dates";

export type Bucket = GetMetricSeriesData["query"]["bucket"];

export const BUCKETS = {
  day: "Day",
  week: "Week",
  month: "Month",
} satisfies Record<Bucket, string>;

export const DEFAULT_BUCKET: Bucket = "week";

/** Days up to today, today included. */
export const PRESETS = [
  { label: "14d", name: "Last 14 days", days: 14 },
  { label: "30d", name: "Last 30 days", days: 30 },
  { label: "90d", name: "Last 90 days", days: 90 },
  { label: "1y", name: "Last year", days: 365 },
];

const DEFAULT_DAYS = 30;

// The API's limit: 5 years
const MAX_SPAN = 1827;

export interface DashboardSearch {
  from?: string | undefined;
  to?: string | undefined;
  bucket?: Bucket | undefined;
}

export interface Range {
  from: string;
  to: string;
}

/** Drops what the API would refuse. */
export function parseSearch(search: Record<string, unknown>): DashboardSearch {
  const { from, to, bucket } = search;
  // Undefined, not left out: the router would keep what the URL has
  return {
    from: typeof from === "string" && isDate(from) ? from : undefined,
    to: typeof to === "string" && isDate(to) ? to : undefined,
    bucket: isBucket(bucket) ? bucket : undefined,
  };
}

function isBucket(value: unknown): value is Bucket {
  return typeof value === "string" && Object.hasOwn(BUCKETS, value);
}

/** The last days up to a date, that date included. */
export function lastDays(to: string, count: number): Range {
  return { from: addDays(to, 1 - count) ?? to, to };
}

/** The range up to today, or of 30 days, where an end is left out. */
export function fillRange(search: DashboardSearch, today: string): Range {
  const to = search.to ?? today;
  return { from: search.from ?? lastDays(to, DEFAULT_DAYS).from, to };
}

/** Of the URL: the last 30 days in place of a range that the API would refuse. */
export function resolveRange(search: DashboardSearch, today: string): Range {
  const range = fillRange(search, today);
  return checkRange(range) === undefined
    ? range
    : lastDays(today, DEFAULT_DAYS);
}

export function checkRange({ from, to }: Range): string | undefined {
  if (from > to) return "The end is before the start.";
  if (daysBetween(from, to) > MAX_SPAN) return "Use at most 5 years.";
  return undefined;
}
