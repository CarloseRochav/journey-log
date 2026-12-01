import type {
  CreateKpiError,
  DeleteKpiError,
  KpiChanges,
  KpiIn,
  KpiOut,
  MetricOut,
  UpdateKpiError,
} from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { tooLong, toNumber } from "../../lib/validate";
import { AGGREGATIONS } from "../metrics/metricForm";

export const PERIODS = {
  day: "Day",
  week: "Week",
  month: "Month",
} satisfies Record<KpiIn["period"], string>;

export const DIRECTIONS = {
  higher_is_better: "At least the target",
  lower_is_better: "At most the target",
} satisfies Record<KpiIn["direction"], string>;

/** What both forms edit. The target is the text of its input. */
export interface KpiValues {
  name: string;
  period: KpiIn["period"];
  agg: KpiIn["agg"];
  target: string;
  direction: KpiIn["direction"];
}

export interface NewKpiValues extends KpiValues {
  /** "" until one is chosen */
  metric_id: string;
}

export const NEW_KPI: NewKpiValues = {
  metric_id: "",
  name: "",
  period: "week",
  agg: "avg",
  target: "",
  direction: "higher_is_better",
};

export function valuesOf(kpi: KpiOut): KpiValues {
  return {
    name: kpi.name,
    period: kpi.period,
    agg: kpi.agg,
    target: String(kpi.target),
    direction: kpi.direction,
  };
}

/** Undefined without a target, which checkTarget refuses before. */
export function toKpiIn(values: NewKpiValues): KpiIn | undefined {
  const target = toNumber(values.target);
  if (target === null) return undefined;
  return {
    metric_id: values.metric_id,
    name: values.name.trim(),
    period: values.period,
    agg: values.agg,
    target,
    direction: values.direction,
  };
}

/** Only what differs, so saving does not undo a change made in another tab. */
export function toKpiChanges(initial: KpiOut, values: KpiValues): KpiChanges {
  const changes: KpiChanges = {};
  const name = values.name.trim();
  const target = toNumber(values.target);
  if (name !== initial.name) changes.name = name;
  if (values.period !== initial.period) changes.period = values.period;
  if (values.agg !== initial.agg) changes.agg = values.agg;
  if (target !== initial.target) changes.target = target;
  if (values.direction !== initial.direction) {
    changes.direction = values.direction;
  }
  return changes;
}

/** Also refuses a metric that has been archived since it was chosen. */
export function checkMetric(
  metricId: string,
  metrics: MetricOut[],
): string | undefined {
  return metrics.some(({ id }) => id === metricId)
    ? undefined
    : "Choose a metric.";
}

export function checkKpiName(name: string): string | undefined {
  return tooLong(name.trim(), 100);
}

export function checkTarget(text: string): string | undefined {
  const target = toNumber(text);
  // JSON has no infinity
  return target !== null && Number.isFinite(target)
    ? undefined
    : "Enter a number.";
}

export function describeKpi(
  { period, agg, target, direction }: KpiOut,
  unit: string,
): string {
  const limit = direction === "higher_is_better" ? "at least" : "at most";
  const goal = `${limit} ${String(target)}`;
  // A count is of values, whatever their unit
  const suffix = unit && agg !== "count" ? ` ${unit}` : "";
  return `${AGGREGATIONS[agg]} per ${PERIODS[period].toLowerCase()} · ${goal}${suffix}`;
}

interface Problem {
  place: "metric" | "form";
  message: string;
}

/** What to show for a failed save or delete. The error is whatever arrived. */
export function kpiProblemOf(
  error: Partial<CreateKpiError | UpdateKpiError | DeleteKpiError> | null,
): Problem | undefined {
  // main.tsx is on the way to the login page
  if (!error || isNotAuthenticated(error)) return undefined;
  const { detail } = error;
  switch (detail) {
    case "unknown_metric":
      return { place: "metric", message: "This metric no longer exists." };
    case "metric_archived":
      return { place: "metric", message: "This metric is archived." };
    case "not_found":
      return { place: "form", message: "This KPI no longer exists." };
    default:
      return {
        place: "form",
        message:
          detail === "invalid_kpi" || Array.isArray(detail)
            ? "The KPI was not accepted. Check the fields."
            : "Could not save. Try again.",
      };
  }
}
