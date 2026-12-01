import { expect, it } from "vitest";

import { milestonesOf } from "./milestones";

it.each([
  { days: 0, achieved: [], next: { days: 7, left: 7, progress: 0 } },
  { days: 6, achieved: [], next: { days: 7, left: 1, progress: 6 / 7 } },
  { days: 7, achieved: [7], next: { days: 30, left: 23, progress: 7 / 30 } },
  {
    days: 30,
    achieved: [7, 30],
    next: { days: 90, left: 60, progress: 30 / 90 },
  },
  {
    days: 364,
    achieved: [7, 30, 90, 180],
    next: { days: 365, left: 1, progress: 364 / 365 },
  },
  { days: 365, achieved: [7, 30, 90, 180, 365], next: undefined },
  { days: 400, achieved: [7, 30, 90, 180, 365], next: undefined },
])("$days days", ({ days, achieved, next }) => {
  expect(milestonesOf(days)).toEqual({ achieved, next });
});
