import type { KpiOut, MetricOut, TrackerOut } from "../../client/types.gen";

export type ChartType = "line" | "bar";

/** A config is plain JSON, as a column of saved widgets would hold it: ids, no objects. */
export type DashboardWidget =
  | { type: "kpi_card"; config: { kpi_id: string } }
  | { type: "abstinence_card"; config: { tracker_id: string } }
  | { type: "metric_chart"; config: { metric_id: string; chart: ChartType } };

/** In the order of the lists, which may have archived metrics and inactive trackers. */
export function buildWidgets(
  kpis: KpiOut[],
  trackers: TrackerOut[],
  metrics: MetricOut[],
): DashboardWidget[] {
  return [
    // Also of an archived metric
    ...kpis.map(({ id }): DashboardWidget => ({
      type: "kpi_card",
      config: { kpi_id: id },
    })),
    ...trackers
      .filter(({ active }) => active)
      .map(({ id }): DashboardWidget => ({
        type: "abstinence_card",
        config: { tracker_id: id },
      })),
    ...metrics
      .filter(
        ({ archived, show_on_dashboard }) => !archived && show_on_dashboard,
      )
      .map((metric): DashboardWidget => ({
        type: "metric_chart",
        config: { metric_id: metric.id, chart: chartOf(metric) },
      })),
  ];
}

/** Bars, from zero, for amounts that add up. */
export function chartOf({ default_agg }: MetricOut): ChartType {
  return default_agg === "sum" || default_agg === "count" ? "bar" : "line";
}
