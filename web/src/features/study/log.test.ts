import { describe, expect, it } from "vitest";

import { lastWeeks, minutes, parseLogSearch, weekStartOf } from "./log";

describe("weekStartOf", () => {
  it.each([
    ["2026-12-07", "2026-12-07"], // a Monday
    ["2026-12-13", "2026-12-07"], // a Sunday
    ["2026-12-09", "2026-12-07"],
    ["2027-01-01", "2026-12-28"], // across a year
  ])("%s starts on %s", (date, monday) => {
    expect(weekStartOf(date)).toBe(monday);
  });
});

describe("lastWeeks", () => {
  it("ends today and starts on the Monday weeks back", () => {
    expect(lastWeeks("2026-12-09", 4)).toEqual({
      from: "2026-11-16",
      to: "2026-12-09",
    });
  });

  it("is this week alone for one week", () => {
    expect(lastWeeks("2026-12-09", 1)).toEqual({
      from: "2026-12-07",
      to: "2026-12-09",
    });
  });
});

describe("parseLogSearch", () => {
  it.each([
    [{ weeks: 26 }, 26],
    [{ weeks: "4" }, 4],
    [{ weeks: 5 }, undefined],
    [{ weeks: "x" }, undefined],
    [{}, undefined],
  ])("%o gives %s", (search, weeks) => {
    expect(parseLogSearch(search)).toEqual({ weeks });
  });
});

describe("minutes", () => {
  it.each([
    [0, "0 min"],
    [45, "45 min"],
    [60, "1 h"],
    [135, "2 h 15 min"],
  ])("%i is %s", (count, text) => {
    expect(minutes(count)).toBe(text);
  });
});
