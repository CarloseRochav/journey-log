// Whether a record, as the server returns it, holds what a save sent (spec 09). When in doubt
// the answer is no: the error then shows, and the form keeps its draft.

type Json = Record<string, unknown>;

export function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const TIME = /^\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

function sameField(stored: unknown, sent: unknown): boolean {
  // Null removes a value, and an absent one is not there
  if (sent === null) return stored === null || stored === undefined;
  if (Array.isArray(sent)) {
    // Tags: a set, in the server's order and in lower case
    if (!Array.isArray(stored)) return false;
    const names = (list: unknown[]) =>
      [...new Set(list.map((item) => String(item).trim().toLowerCase()))]
        .filter((name) => name !== "")
        .sort();
    return JSON.stringify(names(stored)) === JSON.stringify(names(sent));
  }
  if (isObject(sent)) {
    return (
      isObject(stored) &&
      Object.entries(sent).every(([key, value]) =>
        sameField(stored[key], value),
      )
    );
  }
  if (typeof sent === "string" && typeof stored === "string") {
    if (stored === sent) return true;
    // "10:30" is stored as "10:30:00"
    return TIME.test(sent) && TIME.test(stored) && stored === `${sent}:00`;
  }
  return stored === sent;
}

export function holds(record: unknown, sent: unknown): boolean {
  if (!isObject(record) || !isObject(sent)) return false;
  return Object.entries(sent).every(([key, value]) => {
    // The copy the save started from, not a value of the record
    if (key === "updated_at") return true;
    // Without a date the server keeps the note's own
    if (key === "note_date" && value === null) return true;
    if (key === "trashed") return (record.deleted_at !== null) === value;
    return sameField(record[key], value);
  });
}

/** Whether a save sets everything an older one of the same route set, so it can replace it. */
export function covers(newer: unknown, older: unknown): boolean {
  if (!isObject(older)) return true;
  return (
    isObject(newer) &&
    Object.entries(older).every(
      ([key, value]) =>
        Object.hasOwn(newer, key) &&
        (!isObject(value) || covers(newer[key], value)),
    )
  );
}
