import { describe, expect, it } from "vitest";

import type { LapseOut, TrackerOut } from "../../client/types.gen";
import {
  checkPastTime,
  defaultLapseTime,
  lapseValuesOf,
  toLapseChanges,
  toLapseIn,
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

const LAPSE: LapseOut = {
  id: "l1",
  tracker_id: "t1",
  lapse_on: "2026-11-20",
  lapse_time: "21:40:00",
  note: "",
  created_at: "2026-11-20T21:41:00Z",
  voided_at: null,
  void_reason: null,
};

describe("lapse time", () => {
  it("starts at now for today, else unknown", () => {
    expect(defaultLapseTime("2026-11-20", "2026-11-20", "09:05")).toBe("09:05");
    expect(defaultLapseTime("2026-11-19", "2026-11-20", "09:05")).toBe("");
  });

  it("is sent as null when unknown", () => {
    const values = { lapse_on: "2026-11-20", lapse_time: "", note: " x " };
    expect(toLapseIn(values)).toEqual({
      lapse_on: "2026-11-20",
      lapse_time: null,
      note: "x",
    });
    expect(toLapseIn({ ...values, lapse_time: "07:30" }).lapse_time).toBe(
      "07:30",
    );
  });

  it("is a change only when it differs, and clearing sends null", () => {
    const values = lapseValuesOf(LAPSE);
    expect(values.lapse_time).toBe("21:40");
    expect(toLapseChanges(LAPSE, values)).toEqual({});
    expect(toLapseChanges(LAPSE, { ...values, lapse_time: "" })).toEqual({
      lapse_time: null,
    });
    expect(toLapseChanges(LAPSE, { ...values, lapse_time: "08:00" })).toEqual({
      lapse_time: "08:00",
    });
    expect(lapseValuesOf({ ...LAPSE, lapse_time: null }).lapse_time).toBe("");
  });

  it("is not later than now today", () => {
    const today = "2026-11-20";
    expect(checkPastTime("", today, today, "09:00")).toBeUndefined();
    expect(checkPastTime("09:00", today, today, "09:00")).toBeUndefined();
    expect(checkPastTime("09:01", today, today, "09:00")).toBe(
      "This time is in the future.",
    );
    expect(
      checkPastTime("23:00", "2026-11-19", today, "09:00"),
    ).toBeUndefined();
    expect(checkPastTime("9:00", today, today, "09:00")).toBe(
      "Enter a time, or leave it empty.",
    );
    // Kept as it was: a new time zone can have put it in the future
    const initial = lapseValuesOf({ ...LAPSE, lapse_on: today });
    expect(
      checkPastTime("21:40", today, today, "09:00", initial),
    ).toBeUndefined();
  });

  it("shows time_in_future at the time", () => {
    expect(trackerProblemOf({ detail: "time_in_future" })).toEqual({
      place: "time",
      message: "This time is in the future.",
    });
  });
});
