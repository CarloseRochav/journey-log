import type { NoteCreate, NoteOut } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { tooLong } from "../../lib/validate";

/** The editor's values: inputs hold text. */
export interface NoteValues {
  topic_id: string;
  note_date: string;
  title: string;
  body: string;
  source_label: string;
  source_url: string;
  minutes: string;
}

export function newNote(topicId: string): NoteValues {
  return {
    topic_id: topicId,
    // Blank: the API takes today in the user's time zone
    note_date: "",
    title: "",
    body: "",
    source_label: "",
    source_url: "",
    minutes: "",
  };
}

export function valuesOf(note: NoteOut): NoteValues {
  return {
    topic_id: note.topic_id,
    note_date: note.note_date,
    title: note.title ?? "",
    body: note.body,
    source_label: note.source_label ?? "",
    source_url: note.source_url ?? "",
    minutes: note.minutes === null ? "" : String(note.minutes),
  };
}

function orNull(text: string): string | null {
  const trimmed = text.trim();
  return trimmed === "" ? null : trimmed;
}

/** The note's fields, as a create and an update send them: a create adds its id. */
export function toNoteIn(values: NoteValues): Omit<NoteCreate, "id"> {
  return {
    topic_id: values.topic_id,
    note_date: values.note_date === "" ? null : values.note_date,
    title: orNull(values.title),
    body: values.body,
    source_label: orNull(values.source_label),
    source_url: orNull(values.source_url),
    minutes: values.minutes.trim() === "" ? null : Number(values.minutes),
  };
}

export function checkNoteTitle(value: string): string | undefined {
  return tooLong(value.trim(), 200);
}

export function checkNoteBody(value: string): string | undefined {
  return tooLong(value, 200_000);
}

export function checkSourceLabel(value: string): string | undefined {
  return tooLong(value.trim(), 200);
}

export function checkSourceUrl(value: string): string | undefined {
  const url = value.trim();
  if (url === "") return undefined;
  if (!/^https?:\/\//i.test(url)) return "Use a link that starts with https://";
  return tooLong(url, 2000);
}

export function checkMinutes(value: string): string | undefined {
  const text = value.trim();
  if (text === "") return undefined;
  const minutes = Number(text);
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > 1440) {
    return "Enter whole minutes, from 0 to 1440.";
  }
  return undefined;
}

const MESSAGES: Record<string, string> = {
  unknown_topic: "That topic is gone. Reload the page.",
  topic_archived:
    "That topic is archived. Pick another one, or restore it first.",
  not_found: "This note is gone. Reload the page.",
};

export function isStale(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "detail" in error &&
    error.detail === "stale_note"
  );
}

/** What to tell about a failed save; nothing after a 401, which main.tsx handles. */
export function noteProblemOf(error: unknown): string | undefined {
  if (error === null || error === undefined || isNotAuthenticated(error)) {
    return undefined;
  }
  if (
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string" &&
    Object.hasOwn(MESSAGES, error.detail)
  ) {
    return MESSAGES[error.detail];
  }
  return "Could not save the note. Try again.";
}
