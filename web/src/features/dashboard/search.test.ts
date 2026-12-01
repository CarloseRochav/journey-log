import { describe, expect, it } from "vitest";

import { checkRange, lastDays, parseSearch, resolveRange } from "./search";

const TODAY = "2026-11-30";
const DEFAULT = { from: "2026-11-01", to: TODAY };

describe("parseSearch", () => {
  it("keeps valid values", () => {
    const search = { from: "2026-01-01", to: "2026-02-01", bucket: "month" };
    expect(parseSearch(search)).toEqual(search);
  });

  it.each([
    {},
    { from: "2026-02-30", to: "yesterday", bucket: "year" },
    { from: 2026, to: null, bucket: 1 },
    // Names that every object has
    { bucket: "toString" },
  ])("drops %j", (search) => {
    expect(parseSearch(search)).toEqual({
      from: undefined,
      to: undefined,
      bucket: undefined,
    });
  });
});

describe("lastDays", () => {
  it("counts the last day", () => {
    expect(lastDays(TODAY, 14)).toEqual({ from: "2026-11-17", to: TODAY });
    expect(lastDays("2024-03-01", 2)).toEqual({
      from: "2024-02-29",
      to: "2024-03-01",
    });
  });

  it("does not start before year 1", () => {
    expect(lastDays("0001-01-05", 30).from).toBe("0001-01-05");
  });
});

describe("resolveRange", () => {
  it("is the last 30 days by default", () => {
    expect(resolveRange({}, TODAY)).toEqual(DEFAULT);
  });

  it("takes both ends from the URL", () => {
    const range = { from: "2025-01-01", to: "2025-12-31" };
    expect(resolveRange(range, TODAY)).toEqual(range);
  });

  it("fills in one end", () => {
    expect(resolveRange({ to: "2026-06-30" }, TODAY)).toEqual({
      from: "2026-06-01",
      to: "2026-06-30",
    });
    expect(resolveRange({ from: "2026-06-01" }, TODAY)).toEqual({
      from: "2026-06-01",
      to: TODAY,
    });
  });

  it.each([
    { from: "2026-02-01", to: "2026-01-01" },
    { from: "2027-01-01" },
    { from: "2020-01-01", to: "2026-01-01" },
    { from: "0001-01-01" },
  ])("falls back from %j", (search) => {
    expect(resolveRange(search, TODAY)).toEqual(DEFAULT);
  });
});

describe("checkRange", () => {
  it("takes one day, and 1827 days between the ends", () => {
    expect(checkRange({ from: TODAY, to: TODAY })).toBeUndefined();
    const limit = { from: "2020-01-01", to: "2025-01-01" };
    expect(checkRange(limit)).toBeUndefined();
    expect(checkRange({ ...limit, to: "2025-01-02" })).toBe(
      "Use at most 5 years.",
    );
  });
});
