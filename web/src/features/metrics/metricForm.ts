import type {
  DefineMetricError,
  MetricChanges,
  MetricIn,
  MetricOut,
  UpdateMetricError,
} from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";

export const KINDS = {
  number: "Number",
  integer: "Whole number",
  boolean: "Yes or no",
  scale: "Scale",
  duration: "Duration in minutes",
} satisfies Record<MetricIn["kind"], string>;

export const AGGREGATIONS = {
  sum: "Sum",
  avg: "Average",
  min: "Minimum",
  max: "Maximum",
  count: "Count",
} satisfies Record<MetricIn["default_agg"], string>;

/** What both forms edit. The limits are the text of their inputs; blank is no limit. */
export interface MetricValues {
  name: string;
  unit: string;
  min: string;
  max: string;
  default_agg: MetricIn["default_agg"];
}

export interface NewMetricValues extends MetricValues {
  key: string;
  kind: MetricIn["kind"];
}

export const NEW_METRIC: NewMetricValues = {
  key: "",
  name: "",
  unit: "",
  kind: "number",
  min: "",
  max: "",
  default_agg: "avg",
};

export function valuesOf(metric: MetricOut): MetricValues {
  return {
    name: metric.name,
    unit: metric.unit,
    min: metric.min === null ? "" : String(metric.min),
    max: metric.max === null ? "" : String(metric.max),
    default_agg: metric.default_agg,
  };
}

function toLimit(text: string): number | null {
  return text.trim() === "" ? null : Number(text);
}

export function toMetricIn(values: NewMetricValues): MetricIn {
  const isBoolean = values.kind === "boolean";
  return {
    key: values.key.trim(),
    name: values.name.trim(),
    unit: values.unit.trim(),
    kind: values.kind,
    // The form hides the limits of a boolean; these are the starter metric's
    min: isBoolean ? 0 : toLimit(values.min),
    max: isBoolean ? 1 : toLimit(values.max),
    default_agg: values.default_agg,
  };
}

/** Only what differs, so saving does not undo a change made in another tab. */
export function toMetricChanges(
  initial: MetricOut,
  values: MetricValues,
): MetricChanges {
  const changes: MetricChanges = {};
  const name = values.name.trim();
  const unit = values.unit.trim();
  const min = toLimit(values.min);
  const max = toLimit(values.max);
  if (name !== initial.name) changes.name = name;
  if (unit !== initial.unit) changes.unit = unit;
  if (min !== initial.min) changes.min = min;
  if (max !== initial.max) changes.max = max;
  if (values.default_agg !== initial.default_agg) {
    changes.default_agg = values.default_agg;
  }
  return changes;
}

// The API's limits. Not maxLength: it silently cuts a paste, and counts UTF-16 units.

export function checkKey(key: string): string | undefined {
  return /^[a-z][a-z0-9_]{0,62}$/.test(key.trim())
    ? undefined
    : "Use lowercase letters, digits and underscores, starting with a letter; at most 63.";
}

export function checkName(name: string): string | undefined {
  const trimmed = name.trim();
  if (!trimmed) return "Enter a name.";
  return tooLong(trimmed, 100);
}

export function checkUnit(unit: string): string | undefined {
  return tooLong(unit.trim(), 30);
}

function tooLong(text: string, max: number): string | undefined {
  return Array.from(text).length > max
    ? `Use at most ${String(max)} characters.`
    : undefined;
}

export function checkLimit(text: string): string | undefined {
  const limit = toLimit(text);
  // JSON has no infinity: it would be sent as null, which clears the limit
  return limit === null || Number.isFinite(limit)
    ? undefined
    : "Enter a number.";
}

export function checkMax(text: string, minText: string): string | undefined {
  const min = toLimit(minText);
  const max = toLimit(text);
  if (min !== null && max !== null && min > max) {
    return "The maximum is below the minimum.";
  }
  return checkLimit(text);
}

interface Problem {
  place: "key" | "range" | "form";
  message: string;
}

/** What to show for a failed save. The error is whatever arrived. */
export function problemOf(
  error: Partial<DefineMetricError | UpdateMetricError> | null,
): Problem | undefined {
  // main.tsx is on the way to the login page
  if (!error || isNotAuthenticated(error)) return undefined;
  const { detail } = error;
  switch (detail) {
    case "key_exists":
      return {
        place: "key",
        message: "Another metric, maybe an archived one, has this key.",
      };
    case "values_out_of_range":
      return {
        place: "range",
        message: "Some logged values are outside this range.",
      };
    case "not_found":
      return { place: "form", message: "This metric no longer exists." };
    default:
      return {
        place: "form",
        message:
          detail === "invalid_metric" || Array.isArray(detail)
            ? "The metric was not accepted. Check the fields."
            : "Could not save. Try again.",
      };
  }
}
