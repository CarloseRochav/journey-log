import type {
  CreateEntryError,
  EntryIn,
  EntryOut,
  LogEntryError,
  MetricOut,
  UpdateEntryError,
} from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { formatTime, isDate, isTime } from "../../lib/dates";
import { tooLong, toNumber } from "../../lib/validate";
import { withTag } from "./tags";

export interface EntryValues {
  entry_date: string;
  /** HH:MM; blank is unknown */
  entry_time: string;
  title: string;
  tags: string[];
  /** The text of the tag input, which is saved as a tag too */
  newTag: string;
  body: string;
  /** Metric id -> the text of its input; blank is no value */
  metrics: Record<string, string | undefined>;
}

export function newEntry(entry_date: string, entry_time: string): EntryValues {
  return {
    entry_date,
    entry_time,
    title: "",
    tags: [],
    newTag: "",
    body: "",
    metrics: {},
  };
}

export function valuesOf(entry: EntryOut): EntryValues {
  return {
    entry_date: entry.entry_date,
    entry_time: entry.entry_time ? formatTime(entry.entry_time) : "",
    title: entry.title,
    tags: entry.tags,
    newTag: "",
    body: entry.body,
    metrics: Object.fromEntries(
      Object.entries(entry.metrics).map(([id, value]) => [id, String(value)]),
    ),
  };
}

/** Active metrics, and archived ones with a value: that can still be changed or removed. */
export function metricsOf(
  metrics: MetricOut[],
  entry: EntryOut | undefined,
): MetricOut[] {
  return metrics.filter(
    ({ id, archived }) =>
      !archived || (entry && Object.hasOwn(entry.metrics, id)),
  );
}

/** Of the values only what differs, so saving does not undo one logged elsewhere. */
export function toEntryIn(
  values: EntryValues,
  metrics: MetricOut[],
  initial: EntryOut | undefined,
): EntryIn {
  const changed: Record<string, number | null> = {};
  for (const { id } of metrics) {
    const value = toNumber(values.metrics[id] ?? "");
    if (value !== (initial?.metrics[id] ?? null)) changed[id] = value;
  }
  return {
    // Of a stored entry it cannot change, whatever an old draft says
    entry_date: initial?.entry_date ?? values.entry_date,
    entry_time: values.entry_time || null,
    title: values.title.trim(),
    body: values.body,
    tags: withTag(values.tags, values.newTag),
    metrics: changed,
  };
}

export function checkDate(text: string): string | undefined {
  return isDate(text) ? undefined : "Enter a date.";
}

export function checkTime(text: string): string | undefined {
  return text === "" || isTime(text) ? undefined : "Enter a time.";
}

export function checkTitle(title: string): string | undefined {
  return tooLong(title.trim(), 200);
}

export function checkBody(body: string): string | undefined {
  return tooLong(body, 100_000);
}

/** As app.entry_metrics_check. */
export function checkValue(
  text: string,
  { kind, min, max }: MetricOut,
): string | undefined {
  const value = toNumber(text);
  if (value === null) return undefined;
  if (!Number.isFinite(value)) return "Enter a number.";
  if (["integer", "scale", "duration"].includes(kind)) {
    if (!Number.isInteger(value)) return "Enter a whole number.";
  }
  if (kind === "duration" && value < 0) return "Enter 0 or more.";
  if (min !== null && value < min) return `Enter ${String(min)} or more.`;
  if (max !== null && value > max) return `Enter ${String(max)} or less.`;
  return undefined;
}

interface Problem {
  place: "date" | "form";
  message: string;
  /** The metrics are not as the form shows them */
  metricsChanged?: boolean;
}

/** What to show for a failed save. The error is whatever arrived. */
export function problemOf(
  error: Partial<CreateEntryError | UpdateEntryError | LogEntryError> | null,
): Problem | undefined {
  // main.tsx is on the way to the login page
  if (!error || isNotAuthenticated(error)) return undefined;
  const { detail } = error;
  switch (detail) {
    case "entry_exists":
      return { place: "date", message: "This date already has an entry." };
    case "entry_locked":
      return {
        place: "form",
        message:
          "An entry can be changed only on its own date. What you typed is not saved: copy it before you leave.",
      };
    case "not_found":
      return { place: "form", message: "This entry no longer exists." };
    case "unknown_metric":
    case "metric_archived":
    case "invalid_value":
      return {
        place: "form",
        message: "A metric has changed. Check the values and save again.",
        metricsChanged: true,
      };
    default:
      return {
        place: "form",
        message: Array.isArray(detail)
          ? "The entry was not accepted. Check the fields."
          : "Could not save. Try again.",
      };
  }
}
