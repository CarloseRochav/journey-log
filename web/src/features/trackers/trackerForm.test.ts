import { describe, expect, it } from "vitest";

import type { TrackerOut } from "../../client/types.gen";
import {
  toTrackerChanges,
  trackerProblemOf,
  trackerValuesOf,
} from "./trackerForm";

const TRACKER: TrackerOut = {
  id: "t1",
  name: "Caffeine",
  started_on: "2026-11-01",
  active: true,
  craving_metric_id: null,
};
const PAIRED: TrackerOut = { ...TRACKER, craving_metric_id: "m1" };

describe("toTrackerChanges", () => {
  it.each([TRACKER, PAIRED])("is empty without an edit", (tracker) => {
    expect(toTrackerChanges(tracker, trackerValuesOf(tracker))).toEqual({});
  });

  it("keeps the craving metric out of other edits", () => {
    expect(
      toTrackerChanges(PAIRED, { ...trackerValuesOf(PAIRED), name: "Coffee" }),
    ).toEqual({ name: "Coffee" });
  });

  it("pairs with a craving metric, and clears the pairing with null", () => {
    const paired = { ...trackerValuesOf(TRACKER), craving_metric_id: "m1" };
    const cleared = { ...trackerValuesOf(PAIRED), craving_metric_id: "" };
    expect(toTrackerChanges(TRACKER, paired)).toEqual({
      craving_metric_id: "m1",
    });
    expect(toTrackerChanges(PAIRED, cleared)).toEqual({
      craving_metric_id: null,
    });
  });
});

describe("trackerProblemOf", () => {
  it("shows an unknown metric at the craving metric", () => {
    expect(trackerProblemOf({ detail: "unknown_metric" })?.place).toBe(
      "craving",
    );
  });
});
