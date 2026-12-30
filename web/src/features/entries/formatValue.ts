import type { MetricOut } from "../../client/types.gen";

/** A value of a metric, with its unit. */
export function formatValue({ kind, unit }: MetricOut, value: number): string {
  if (kind === "boolean") return value === 1 ? "Yes" : "No";
  return unit ? `${String(value)} ${unit}` : String(value);
}
