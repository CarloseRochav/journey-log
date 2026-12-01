/** Today's date in a time zone, as YYYY-MM-DD. */
export function todayIn(timeZone: string): string {
  const now = new Date();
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
