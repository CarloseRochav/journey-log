import { describe, expect, it } from "vitest";

import type { KpiOut, MetricOut } from "../../client/types.gen";
import {
  checkKpiName,
  checkMetric,
  checkTarget,
  describeKpi,
  kpiProblemOf,
  NEW_KPI,
  toKpiChanges,
  toKpiIn,
  valuesOf,
} from "./kpiForm";

const KPI: KpiOut = {
  id: "k1",
  metric_id: "m1",
  name: "Sleep more",
  period: "week",
  agg: "avg",
  target: 7.5,
  direction: "higher_is_better",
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

describe("checkTarget", () => {
  it.each(["0", "-3", "7.5", "1e3", " 8 "])("accepts %j", (text) => {
    expect(checkTarget(text)).toBeUndefined();
  });

  it.each(["", "  ", "seven", "1e400", "-Infinity", "NaN"])(
    "refuses %j",
    (text) => {
      expect(checkTarget(text)).toBe("Enter a number.");
    },
  );
});

describe("checkMetric", () => {
  it("accepts only a metric of the list", () => {
    expect(checkMetric("m1", [METRIC])).toBeUndefined();
    expect(checkMetric("", [METRIC])).toBe("Choose a metric.");
    expect(checkMetric("m1", [])).toBe("Choose a metric.");
  });
});

describe("checkKpiName", () => {
  it("is optional, with at most 100 characters", () => {
    expect(checkKpiName("")).toBeUndefined();
    expect(checkKpiName("a".repeat(100))).toBeUndefined();
    expect(checkKpiName("a".repeat(101))).toBeTruthy();
  });
});

describe("toKpiIn", () => {
  it("trims the name and reads the target", () => {
    expect(
      toKpiIn({ ...NEW_KPI, metric_id: "m1", name: " Run ", target: "0" }),
    ).toEqual({
      metric_id: "m1",
      name: "Run",
      period: "week",
      agg: "avg",
      target: 0,
      direction: "higher_is_better",
    });
  });

  it("needs a target", () => {
    expect(toKpiIn({ ...NEW_KPI, metric_id: "m1" })).toBeUndefined();
  });
});

describe("toKpiChanges", () => {
  it("is empty without an edit", () => {
    expect(toKpiChanges(KPI, valuesOf(KPI))).toEqual({});
  });

  it("has only what differs", () => {
    expect(
      toKpiChanges(KPI, { ...valuesOf(KPI), name: " ", target: "0" }),
    ).toEqual({ name: "", target: 0 });
    expect(
      toKpiChanges(KPI, {
        ...valuesOf(KPI),
        period: "day",
        agg: "max",
        direction: "lower_is_better",
      }),
    ).toEqual({ period: "day", agg: "max", direction: "lower_is_better" });
  });
});

describe("describeKpi", () => {
  it("has the unit of the metric, except for a count", () => {
    expect(describeKpi(KPI, "h")).toBe("Average per week · at least 7.5 h");
    expect(describeKpi(KPI, "")).toBe("Average per week · at least 7.5");
    expect(
      describeKpi(
        { ...KPI, agg: "count", target: 3, direction: "lower_is_better" },
        "h",
      ),
    ).toBe("Count per week · at most 3");
  });
});

describe("kpiProblemOf", () => {
  it("shows the problem of a metric at the metric", () => {
    expect(kpiProblemOf({ detail: "metric_archived" })?.place).toBe("metric");
    expect(kpiProblemOf({ detail: "unknown_metric" })?.place).toBe("metric");
  });

  it("shows any other at the form", () => {
    expect(kpiProblemOf({ detail: "invalid_kpi" })).toEqual({
      place: "form",
      message: "The KPI was not accepted. Check the fields.",
    });
    expect(kpiProblemOf({ detail: "not_found" })?.place).toBe("form");
    expect(kpiProblemOf({})?.message).toBe("Could not save. Try again.");
  });

  it("is none without an error or a session", () => {
    expect(kpiProblemOf(null)).toBeUndefined();
    expect(kpiProblemOf({ detail: "not_authenticated" })).toBeUndefined();
  });
});
