import { describe, expect, it } from "vitest";

import {
  formatDelta,
  formatPeriod,
  formatValue,
  kpiStateOf,
  percentOf,
  unitFor,
} from "./format";

it("formatValue adds the unit, and shows a dash without a value", () => {
  expect(formatValue(7.25, "h")).toBe("7.25 h");
  expect(formatValue(0)).toBe("0");
  expect(formatValue(null, "h")).toBe("—");
});

it("unitFor has none for a count", () => {
  expect(unitFor("avg", "h")).toBe("h");
  expect(unitFor("count", "h")).toBe("");
});

describe("formatDelta", () => {
  it.each([
    { delta: 1.5, pct_change: 25, text: "+1.5 h (+25%)" },
    { delta: -2, pct_change: -12.5, text: "−2 h (−12.5%)" },
    { delta: 0, pct_change: 0, text: "0 h (0%)" },
    // The previous value is 0
    { delta: 3, pct_change: null, text: "+3 h" },
    { delta: null, pct_change: null, text: undefined },
  ])("$delta, $pct_change", ({ text, ...comparison }) => {
    expect(formatDelta(comparison, "h")).toBe(text);
  });
});

it("kpiStateOf tells no data from a missed goal", () => {
  expect(kpiStateOf({ met: true })).toBe("met");
  expect(kpiStateOf({ met: false })).toBe("not_met");
  expect(kpiStateOf({ met: null })).toBe("no_data");
});

it.each([
  [null, undefined],
  [-0.5, 0],
  [0, 0],
  [0.29, 29],
  [0.5, 50],
  [0.9999, 99],
  [1, 100],
  [3.2, 100],
])("percentOf %j is %j", (progress, percent) => {
  expect(percentOf(progress)).toBe(percent);
});

it("formatPeriod shows one day once", () => {
  expect(formatPeriod("2026-11-30", "2026-11-30")).not.toContain("–");
  expect(formatPeriod("2026-11-30", "2026-12-06")).toContain("–");
});
