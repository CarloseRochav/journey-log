import type {
  CreateLapseError,
  CreateTrackerError,
  LapseChanges,
  LapseIn,
  LapseOut,
  TrackerChanges,
  TrackerOut,
  UnvoidLapseError,
  UpdateLapseError,
  UpdateTrackerError,
  VoidLapseError,
} from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { isDate } from "../../lib/dates";
import { tooLong } from "../../lib/validate";

export const STATES = { active: "Active", inactive: "Inactive" } as const;

export interface TrackerValues {
  name: string;
  started_on: string;
  state: keyof typeof STATES;
  /** "" is none */
  craving_metric_id: string;
}

export interface LapseValues {
  lapse_on: string;
  note: string;
}

export function trackerValuesOf(tracker: TrackerOut): TrackerValues {
  return {
    name: tracker.name,
    started_on: tracker.started_on,
    state: tracker.active ? "active" : "inactive",
    craving_metric_id: tracker.craving_metric_id ?? "",
  };
}

/** Only what differs, so saving does not undo a change made in another tab. */
export function toTrackerChanges(
  initial: TrackerOut,
  values: TrackerValues,
): TrackerChanges {
  const changes: TrackerChanges = {};
  const name = values.name.trim();
  const active = values.state === "active";
  if (name !== initial.name) changes.name = name;
  if (values.started_on !== initial.started_on) {
    changes.started_on = values.started_on;
  }
  if (active !== initial.active) changes.active = active;
  const cravingMetricId = values.craving_metric_id || null;
  if (cravingMetricId !== initial.craving_metric_id) {
    changes.craving_metric_id = cravingMetricId;
  }
  return changes;
}

export function toLapseIn(values: LapseValues): LapseIn {
  return { lapse_on: values.lapse_on, note: values.note.trim() };
}

/** As toTrackerChanges. */
export function toLapseChanges(
  initial: LapseOut,
  values: LapseValues,
): LapseChanges {
  const changes: LapseChanges = {};
  if (values.lapse_on !== initial.lapse_on) changes.lapse_on = values.lapse_on;
  if (values.note !== initial.note) changes.note = values.note.trim();
  return changes;
}

export function checkName(name: string): string | undefined {
  const trimmed = name.trim();
  if (!trimmed) return "Enter a name.";
  return tooLong(trimmed, 100);
}

/** Not after today, unless it stays: a new time zone can have put it in the future. */
export function checkPastDate(
  text: string,
  today: string,
  initial?: string,
): string | undefined {
  if (!isDate(text)) return "Enter a date.";
  if (text !== initial && text > today) return "This date is in the future.";
  return undefined;
}

export function checkNote(note: string): string | undefined {
  return tooLong(note.trim(), 1000);
}

export function checkReason(reason: string): string | undefined {
  return tooLong(reason.trim(), 500);
}

interface Problem {
  place: "name" | "date" | "craving" | "form";
  message: string;
}

type TrackerError =
  | CreateTrackerError
  | UpdateTrackerError
  | CreateLapseError
  | UpdateLapseError
  | VoidLapseError
  | UnvoidLapseError;

/** What to show for a failed save. The error is whatever arrived. */
export function trackerProblemOf(
  error: Partial<TrackerError> | null,
): Problem | undefined {
  // main.tsx is on the way to the login page
  if (!error || isNotAuthenticated(error)) return undefined;
  const { detail } = error;
  switch (detail) {
    case "tracker_exists":
      return { place: "name", message: "Another tracker has this name." };
    case "lapse_before_start":
      return {
        place: "date",
        message: "A lapse cannot be before the tracker's start date.",
      };
    case "date_in_future":
      return { place: "date", message: "This date is in the future." };
    case "unknown_metric":
      return { place: "craving", message: "This metric no longer exists." };
    case "not_found":
      return { place: "form", message: "This no longer exists." };
    default:
      return {
        place: "form",
        message: Array.isArray(detail)
          ? "This was not accepted. Check the fields."
          : "Could not save. Try again.",
      };
  }
}
