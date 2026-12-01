import { describe, expect, it } from "vitest";

import type { KpiOut, MetricOut, TrackerOut } from "../../client/types.gen";
import { buildWidgets, chartOf } from "./widgets";

const KPI: KpiOut = {
  id: "k1",
  metric_id: "m1",
  name: "Sleep more",
  period: "week",
  agg: "avg",
  target: 7.5,
  direction: "higher_is_better",
};

const TRACKER: TrackerOut = {
  id: "t1",
  name: "Caffeine",
  started_on: "2026-01-01",
  active: true,
  craving_metric_id: null,
};

const METRIC: MetricOut = {
  id: "m1",
  key: "sleep",
  name: "Sleep",
  unit: "h",
  kind: "number",
  min: 0,
  max: 24,
  default_agg: "avg",
  archived: false,
  show_on_dashboard: true,
};

describe("buildWidgets", () => {
  it("is empty without anything to show", () => {
    expect(buildWidgets([], [], [])).toEqual([]);
  });

  it("has KPIs, then trackers, then metrics, each in the order of its list", () => {
    const widgets = buildWidgets(
      [KPI, { ...KPI, id: "k2" }],
      [TRACKER, { ...TRACKER, id: "t2", craving_metric_id: "m1" }],
      [METRIC, { ...METRIC, id: "m2", default_agg: "sum" }],
    );
    expect(widgets).toEqual([
      { type: "kpi_card", config: { kpi_id: "k1" } },
      { type: "kpi_card", config: { kpi_id: "k2" } },
      { type: "abstinence_card", config: { tracker_id: "t1" } },
      { type: "abstinence_card", config: { tracker_id: "t2" } },
      { type: "metric_chart", config: { metric_id: "m1", chart: "line" } },
      { type: "metric_chart", config: { metric_id: "m2", chart: "bar" } },
    ]);
    // As a jsonb column would give it back
    expect(JSON.parse(JSON.stringify(widgets))).toEqual(widgets);
  });

  it("leaves out inactive trackers, and archived and hidden metrics", () => {
    expect(
      buildWidgets(
        [],
        [{ ...TRACKER, active: false }],
        [
          { ...METRIC, archived: true },
          { ...METRIC, show_on_dashboard: false },
        ],
      ),
    ).toEqual([]);
  });

  it("keeps the KPI of an archived metric", () => {
    expect(buildWidgets([KPI], [], [{ ...METRIC, archived: true }])).toEqual([
      { type: "kpi_card", config: { kpi_id: "k1" } },
    ]);
  });
});

it.each([
  ["sum", "bar"],
  ["count", "bar"],
  ["avg", "line"],
  ["min", "line"],
  ["max", "line"],
] as const)("chartOf %s is %s", (default_agg, chart) => {
  expect(chartOf({ ...METRIC, default_agg })).toBe(chart);
});
