/** Today's date in a time zone, as YYYY-MM-DD; or that of another moment. */
export function todayIn(timeZone: string, now = new Date()): string {
  try {
    return formatIn(timeZone, now);
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    // Postgres knows a few zones that the browser does not, such as posix/UTC
    return formatIn(undefined, now);
  }
}

function formatIn(timeZone: string | undefined, date: Date): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    calendar: "gregory",
    numberingSystem: "latn",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** The time of day in a time zone, as HH:MM on a 24-hour clock; now, or at another moment. */
export function nowTimeIn(timeZone: string, now = new Date()): string {
  try {
    return timeIn(timeZone, now);
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return timeIn(undefined, now);
  }
}

function timeIn(timeZone: string | undefined, date: Date): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    numberingSystem: "latn",
    hourCycle: "h23",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((item) => item.type === type)?.value ?? "";
  return `${part("hour")}:${part("minute")}`;
}

/** Whether a text is a time of day as the time input gives it: HH:MM. */
export function isTime(text: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(text);
}

/** A time of the API (HH:MM:SS) as HH:MM. */
export function formatTime(time: string): string {
  return time.slice(0, 5);
}

/** Whether a text is a date that the API takes: YYYY-MM-DD, from year 1. */
export function isDate(text: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text) || text.startsWith("0000")) {
    return false;
  }
  const date = new Date(`${text}T00:00:00Z`);
  // A day such as February 30 is moved to the next month
  return (
    !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === text
  );
}

const dateFormat = new Intl.DateTimeFormat(undefined, {
  // Of a date without a time: in another zone it could be the day before
  timeZone: "UTC",
  weekday: "short",
  year: "numeric",
  month: "short",
  day: "numeric",
});

export function formatDate(date: string): string {
  return dateFormat.format(new Date(`${date}T00:00:00Z`));
}

/** A day, with its time when known. */
export function formatMoment(date: string, time: string | null): string {
  const day = formatDate(date);
  return time ? `${day}, ${formatTime(time)}` : day;
}

/** A timestamp of the API as the day and time it was in a time zone. */
export function formatInstant(timeZone: string, timestamp: string): string {
  const moment = new Date(timestamp);
  return formatMoment(todayIn(timeZone, moment), nowTimeIn(timeZone, moment));
}

const DAY_MS = 86_400_000;

/** A date some days later, or earlier. Undefined outside the years 1 to 9999. */
export function addDays(date: string, count: number): string | undefined {
  const time = Date.parse(`${date}T00:00:00Z`) + count * DAY_MS;
  if (Number.isNaN(new Date(time).getTime())) return undefined;
  // A year outside 0 to 9999 has a sign and six digits, which isDate refuses
  const moved = new Date(time).toISOString().slice(0, -14);
  return isDate(moved) ? moved : undefined;
}

/** How many days the second date is after the first. */
export function daysBetween(from: string, to: string): number {
  return (
    (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS
  );
}
