// Drafts of every form in localStorage (spec 09), so a failed save, a reload or a crash loses no
// text. Storage can be blocked or full: every access is guarded, and without storage there is
// no draft. Keys carry the user's id from the current /me, so one person's text never reaches
// another account on a shared browser.

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { meOptions } from "./me";

const PREFIX = "draft:";
/** How long typing must pause before the draft is written. */
export const DRAFT_DELAY_MS = 300;

// The pending writes of the forms on the page, so logout can see and clear them
const flushers = new Set<() => void>();

/** Writes every form's pending draft now, without waiting for the pause in typing. */
export function flushDrafts(): void {
  for (const flush of flushers) flush();
}

/** `draft:<user id>:<form>:<record id, "new", or "new:<parent id>">` */
export function draftKey(userId: string, form: string, record: string): string {
  return `${PREFIX}${userId}:${form}:${record}`;
}

/** The saved draft, or null when there is none, it is not JSON, or storage is blocked. */
export function readDraft(key: string): unknown {
  try {
    const text = localStorage.getItem(key);
    return text === null ? null : (JSON.parse(text) as unknown);
  } catch {
    return null;
  }
}

export function writeDraft(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Blocked or full: the text stays in the form only
  }
}

export function clearDraft(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Blocked: there was nothing to clear
  }
}

function userKeys(userId: string): string[] {
  const prefix = `${PREFIX}${userId}:`;
  try {
    const keys: string[] = [];
    for (let index = 0; index < localStorage.length; index++) {
      const key = localStorage.key(index);
      if (key?.startsWith(prefix)) keys.push(key);
    }
    return keys;
  } catch {
    return [];
  }
}

/** Whether the user has any draft, study drafts included. */
export function hasDrafts(userId: string): boolean {
  return userKeys(userId).length > 0;
}

/** Removes every draft of the user (at logout), and no one else's. */
export function clearUserDrafts(userId: string): void {
  for (const key of userKeys(userId)) clearDraft(key);
}

function kindOf(value: unknown): string {
  if (Array.isArray(value)) return "array";
  if (value === null) return "null";
  return typeof value;
}

/**
 * The draft over the form's values. Only the fields the form has, of the same kind, are taken:
 * a draft from an older version of the form cannot break it.
 */
export function mergeDraft<T extends object>(defaults: T, stored: unknown): T {
  if (kindOf(stored) !== "object") return defaults;
  const merged = { ...defaults } as Record<string, unknown>;
  for (const [name, value] of Object.entries(
    stored as Record<string, unknown>,
  )) {
    if (!Object.hasOwn(defaults, name)) continue;
    const expected = (defaults as Record<string, unknown>)[name];
    if (kindOf(value) === kindOf(expected)) merged[name] = value;
  }
  return merged as T;
}

/** JSON with sorted keys, so two values compare by content. */
function canonical(value: unknown): string {
  return JSON.stringify(value, (_name, inner: unknown) =>
    kindOf(inner) === "object"
      ? Object.fromEntries(
          Object.entries(inner as Record<string, unknown>).sort(([a], [b]) =>
            a < b ? -1 : a > b ? 1 : 0,
          ),
        )
      : inner,
  );
}

export function sameValues(a: unknown, b: unknown): boolean {
  return canonical(a) === canonical(b);
}

// Spec 07's study drafts: a note's body under a key without the user. Read only to be moved.
export function legacyNoteKey(noteId: string): string {
  return `study-draft:${noteId}`;
}

export function legacyNewNoteKey(topicId: string): string {
  return `study-draft:new:${topicId}`;
}

/**
 * Moves an old study draft to the user's key. Only for a note or topic the API has just
 * returned to this user: never in bulk, or another account's text would move too.
 */
export function adoptLegacyDraft(
  legacyKey: string,
  key: string,
  toValues: (body: string) => unknown,
): void {
  let body: string | null;
  try {
    body = localStorage.getItem(legacyKey);
  } catch {
    return;
  }
  if (body === null) return;
  // A draft under the new key is newer: it can only have been written after this release
  if (readDraft(key) === null) writeDraft(key, toValues(body));
  clearDraft(legacyKey);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const NIL_UUID = "00000000-0000-0000-0000-000000000000";
// The field of a new record's draft that holds its client id
const CLIENT_ID = "clientId";

/** The client id kept in a stored draft, or a new one. */
function storedClientId(key: string | null): string {
  const stored = key === null ? null : readDraft(key);
  if (kindOf(stored) === "object") {
    const id = (stored as Record<string, unknown>)[CLIENT_ID];
    if (typeof id === "string" && UUID.test(id) && id !== NIL_UUID) return id;
  }
  return crypto.randomUUID();
}

/** What a draft stores: the values, with the new record's client id when it has one. */
function withClientId(values: object, clientId: string | null): unknown {
  return clientId === null ? values : { ...values, [CLIENT_ID]: clientId };
}

interface DraftOptions<T> {
  /** Whether two values hold the same text; by default every field counts. */
  same?: (a: T, b: T) => boolean;
  /**
   * A form for a new record: the draft keeps the record's client id (spec 09), made once, so
   * every attempt to create it sends the same one, a reload included.
   */
  clientId?: boolean;
  /** An old study draft to move to this form's key first (see adoptLegacyDraft). */
  legacy?: { key: string; toValues: (body: string) => T };
}

export interface Draft<T> {
  /** The saved draft over the form's values, when it differs from them; null otherwise. */
  offered: T | null;
  /** Keeps the form's values, after a pause in typing. */
  write: (values: T) => void;
  /** Removes the draft: after a successful save, or "Discard draft". */
  clear: () => void;
  /** Stops offering the draft, which stays saved: after "Restore draft". */
  dismiss: () => void;
  /** Saves these values now and offers them: text the form is about to replace. */
  keep: (values: T) => void;
  /** Saves these values now, without offering them: just before a create is sent. */
  persist: (values: T) => void;
  /**
   * The new record's client id (option clientId), to send with its create. Kept until a
   * successful save or "Discard draft" clears the draft, which makes the next one.
   */
  clientId: () => string;
}

/**
 * The draft of one form. The user comes from the current session's /me, never from storage:
 * without one, nothing is read or written.
 */
export function useDraft<T extends object>(
  form: string,
  record: string,
  initial: T,
  {
    same = sameValues,
    legacy,
    clientId: hasClientId = false,
  }: DraftOptions<T> = {},
): Draft<T> {
  // Disabled: only reads what the layout's check put in the cache, and follows it
  const { data: user } = useQuery({ ...meOptions, enabled: false });
  const key = user ? draftKey(user.id, form, record) : null;

  // Read before the first write can replace the stored draft
  const [clientId, setClientId] = useState(() => storedClientId(key));

  const latest = useRef({ initial, same, clientId, withClientId: hasClientId });
  useEffect(() => {
    latest.current = { initial, same, clientId, withClientId: hasClientId };
  });

  function offer(forKey: string | null): T | null {
    if (forKey === null) return null;
    if (legacy) adoptLegacyDraft(legacy.key, forKey, legacy.toValues);
    const stored = readDraft(forKey);
    if (stored === null) return null;
    const merged = mergeDraft(initial, stored);
    return same(merged, initial) ? null : merged;
  }
  const [offered, setOffered] = useState(() => offer(key));
  // Another user's session in this page: their draft, not the last one's
  const [offeredFor, setOfferedFor] = useState(key);
  if (offeredFor !== key) {
    setOfferedFor(key);
    setOffered(offer(key));
    setClientId(storedClientId(key));
  }

  // Text written while a draft is offered and not restored is another record's. With the
  // draft's id it would replace the record of a create that is on its way, or was stored with
  // a lost answer (spec 09, slice 04). Restoring takes the draft's id back
  const offering = useRef(false);
  const draftId = useRef<string | null>(null);
  useEffect(() => {
    offering.current = offered !== null;
  });
  function takeOwnId() {
    if (!hasClientId || !offering.current || draftId.current !== null) return;
    draftId.current = latest.current.clientId;
    const own = crypto.randomUUID();
    latest.current = { ...latest.current, clientId: own };
    setClientId(own);
  }

  // What is stored: the values, with the new record's client id. Only refs, as flush
  const idToStore = () =>
    latest.current.withClientId ? latest.current.clientId : null;

  const pending = useRef<{ key: string; values: T } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // Whether this form has written: until then, values equal to the server's clear nothing, so
  // the form's first render cannot remove the draft it offers
  const wrote = useRef(false);
  // What this form stored last, and whether it is still on the page: a save can end long after
  // its form is gone, when the draft may be a newer form's (spec 09, slice 04)
  const stored = useRef<unknown>(null);
  const mounted = useRef(true);

  const takeOwnIdRef = useRef(takeOwnId);

  // Only refs: the copy that the unmount keeps is as good as the latest
  function flush() {
    clearTimeout(timer.current);
    const next = pending.current;
    pending.current = null;
    if (!next) return;
    if (latest.current.same(next.values, latest.current.initial)) {
      if (wrote.current) clearDraft(next.key);
      return;
    }
    wrote.current = true;
    takeOwnIdRef.current();
    stored.current = withClientId(
      next.values,
      latest.current.withClientId ? latest.current.clientId : null,
    );
    writeDraft(next.key, stored.current);
  }

  useEffect(() => {
    mounted.current = true;
    window.addEventListener("pagehide", flush);
    flushers.add(flush);
    return () => {
      mounted.current = false;
      flushers.delete(flush);
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, []);

  return {
    offered,
    write: (values) => {
      if (key === null) return;
      pending.current = { key, values };
      clearTimeout(timer.current);
      timer.current = setTimeout(flush, DRAFT_DELAY_MS);
    },
    clear: () => {
      clearTimeout(timer.current);
      pending.current = null;
      wrote.current = false;
      if (
        key !== null &&
        (mounted.current || sameValues(readDraft(key), stored.current))
      ) {
        clearDraft(key);
      }
      setOffered(null);
      // The next record's. Discard too: the discarded draft's record may have been stored,
      // and new text sent with its id would get that record back instead (spec 09)
      draftId.current = null;
      offering.current = false;
      const next = crypto.randomUUID();
      latest.current = { ...latest.current, clientId: next };
      setClientId(next);
    },
    dismiss: () => {
      if (draftId.current !== null) {
        latest.current = { ...latest.current, clientId: draftId.current };
        setClientId(draftId.current);
        draftId.current = null;
      }
      offering.current = false;
      setOffered(null);
    },
    keep: (values) => {
      if (key === null) return;
      clearTimeout(timer.current);
      pending.current = null;
      wrote.current = true;
      stored.current = withClientId(values, idToStore());
      writeDraft(key, stored.current);
      setOffered(values);
    },
    persist: (values) => {
      if (key === null) return;
      clearTimeout(timer.current);
      pending.current = null;
      wrote.current = true;
      takeOwnId();
      stored.current = withClientId(values, idToStore());
      writeDraft(key, stored.current);
    },
    clientId: () => latest.current.clientId,
  };
}

/** Writes the draft whenever the form's values change. */
export function useWriteDraft<T>(draft: Draft<T>, values: T): void {
  const { write } = draft;
  const writeRef = useRef(write);
  useEffect(() => {
    writeRef.current = write;
  });
  useEffect(() => {
    writeRef.current(values);
  }, [values]);
}
