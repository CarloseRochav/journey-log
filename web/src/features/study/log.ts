import { addDays } from "../../lib/dates";

/** How many weeks the log page shows, up to this one. */
export const WEEK_CHOICES = [4, 12, 26, 52] as const;
export type Weeks = (typeof WEEK_CHOICES)[number];
export const DEFAULT_WEEKS: Weeks = 12;

export interface LogSearch {
  weeks?: Weeks | undefined;
}

export function parseLogSearch(search: Record<string, unknown>): LogSearch {
  // The router parses ?weeks=12 as a number
  const weeks = Number(search.weeks);
  return {
    weeks: WEEK_CHOICES.find((choice) => choice === weeks),
  };
}

/** The Monday of a date's week, as the API's weeks start. */
export function weekStartOf(date: string): string {
  // 0 is Sunday
  const weekday = new Date(`${date}T00:00:00Z`).getUTCDay();
  return addDays(date, -((weekday + 6) % 7)) ?? date;
}

/** From the Monday some weeks back, this week being the last, to today. */
export function lastWeeks(today: string, weeks: number) {
  const monday = weekStartOf(today);
  return { from: addDays(monday, -7 * (weeks - 1)) ?? monday, to: today };
}

export function minutes(count: number): string {
  if (count < 60) return `${String(count)} min`;
  const rest = count % 60;
  const hours = `${String(Math.floor(count / 60))} h`;
  return rest === 0 ? hours : `${hours} ${String(rest)} min`;
}

export function notes(count: number): string {
  return count === 1 ? "1 note" : `${String(count)} notes`;
}

export function days(count: number): string {
  return count === 1 ? "1 day" : `${String(count)} days`;
}
