import { describe, expect, it } from "vitest";

import type { RunOut } from "../../client/types.gen";
import { barWidth, formatDuration, runRange } from "./runs";

const RUN: RunOut = {
  started_on: "2026-03-04",
  started_time: "21:40:00",
  started_by: "l1",
  ended_on: "2026-04-12",
  ended_time: null,
  ended_by: "l2",
  days: 38,
  minutes: null,
  is_current: false,
  is_longest: true,
};

describe("formatDuration", () => {
  it.each([
    [null, undefined],
    [0, "0 min"],
    [40, "40 min"],
    [60, "1 h"],
    [312, "5 h 12 min"],
    [24 * 60, "1 d 0 h"],
    [39 * 24 * 60 + 11 * 60 + 59, "39 d 11 h"],
  ])("%s minutes is %s", (minutes, expected) => {
    expect(formatDuration(minutes)).toBe(expected);
  });
});

describe("barWidth", () => {
  it.each([
    [10, 10, 100],
    [5, 10, 50],
    [1, 3, 33],
    [0, 10, 0],
    [0, 0, 0],
  ])("%s of %s days is %s%%", (days, longest, expected) => {
    expect(barWidth(days, longest)).toBe(expected);
  });
});

describe("runRange", () => {
  it("shows a time only where it is known", () => {
    expect(runRange(RUN)).toBe("Wed, Mar 4, 2026, 21:40 → Sun, Apr 12, 2026");
  });

  it("ends today for the current run", () => {
    const current = {
      ...RUN,
      ended_on: null,
      ended_by: null,
      is_current: true,
    };
    expect(runRange(current)).toMatch(/ → today$/);
  });
});
