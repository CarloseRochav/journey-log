import type { RunOut } from "../../client/types.gen";
import { formatDate, formatTime } from "../../lib/dates";

/** How long a run lasted: 39 d 11 h, 5 h 12 min, 40 min. Undefined when unknown. */
export function formatDuration(minutes: number | null): string | undefined {
  if (minutes === null) return undefined;
  const day = 24 * 60;
  if (minutes >= day) {
    const hours = Math.floor((minutes % day) / 60);
    return `${String(Math.floor(minutes / day))} d ${String(hours)} h`;
  }
  if (minutes >= 60) {
    const rest = minutes % 60;
    const hours = `${String(Math.floor(minutes / 60))} h`;
    return rest > 0 ? `${hours} ${String(rest)} min` : hours;
  }
  return `${String(minutes)} min`;
}

/** The bar of a run, as a percentage of the longest run. */
export function barWidth(days: number, longest: number): number {
  if (longest <= 0 || days <= 0) return 0;
  return Math.min(100, Math.round((days / longest) * 100));
}

/** A day of a run, with its time when known. */
export function formatMoment(date: string, time: string | null): string {
  const day = formatDate(date);
  return time ? `${day}, ${formatTime(time)}` : day;
}

/** Where the run began and ended: "…, 21:40 → today" for the current one. */
export function runRange(run: RunOut): string {
  const from = formatMoment(run.started_on, run.started_time);
  const to =
    run.ended_on === null
      ? "today"
      : formatMoment(run.ended_on, run.ended_time);
  return `${from} → ${to}`;
}
