// The fetch of the API client (spec 09, slice 04). A request without an answer waits for the
// server and is sent again; saves of one record go one at a time, in the order the user made
// them, and a save that a newer one replaces is not sent again. Login and logout are sent once.

import { fetchWithTimeout, Unreachable } from "./api";
import { covers, holds, isObject } from "./holds";
import { serverAwake, startWaiting, WAKE_LIMIT_MS } from "./waking";

/** Sent once, without waiting: a login counts against its limits, health is the poll itself. */
const SENT_ONCE = new Set([
  "/api/auth/login",
  "/api/auth/logout",
  "/api/health",
]);

const UNAVAILABLE = new Set([502, 503, 504]);

/** A response read to its end, so that several callers can each have one. */
interface Answer {
  status: number;
  headers: Headers;
  body: ArrayBuffer;
}

function toResponse({ status, headers, body }: Answer): Response {
  // A 204 must not have a body, not even an empty one
  return new Response(body.byteLength > 0 ? body : null, { status, headers });
}

function jsonAnswer(record: unknown, status = 200): Answer {
  return {
    status,
    headers: new Headers({ "Content-Type": "application/json" }),
    body: new TextEncoder().encode(JSON.stringify(record)).buffer,
  };
}

function parse(body: string | ArrayBuffer): unknown {
  try {
    const text =
      typeof body === "string" ? body : new TextDecoder().decode(body);
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

/** One attempt. An answer that breaks off is no answer. */
async function attempt(
  send: typeof fetch,
  request: Request,
  body: string | undefined,
): Promise<Answer> {
  // From the text each time: the body of a request can be sent only once
  const response = await send(
    new Request(request, body === undefined ? {} : { body }),
  );
  try {
    return {
      status: response.status,
      headers: response.headers,
      body: await response.arrayBuffer(),
    };
  } catch (error) {
    if (request.signal.aborted) throw error;
    throw new Unreachable(error);
  }
}

interface Outcome {
  answer: Answer;
  /** An earlier attempt had no answer: the server may have applied it. */
  uncertain: boolean;
}

/** Sends until the server answers, for up to 90 s after the first failure. */
async function sendUntilAnswered(
  send: typeof fetch,
  request: Request,
  stop: AbortSignal,
  body?: string,
  // Before each attempt: throws Unreachable when it must not, or cannot yet, be sent
  before?: (again: boolean) => Promise<void>,
): Promise<Outcome> {
  let deadline: number | undefined;
  let stopWaiting: (() => void) | undefined;
  try {
    for (;;) {
      let answer: Answer | undefined;
      let failure: unknown;
      try {
        if (before) {
          await before(deadline !== undefined);
          // Dropped or replaced while that was on its way
          if (stop.aborted) throw new Unreachable("dropped");
        }
        answer = await attempt(send, request, body);
      } catch (error) {
        if (!(error instanceof Unreachable)) throw error;
        failure = error;
      }
      if (answer && !UNAVAILABLE.has(answer.status)) {
        return { answer, uncertain: deadline !== undefined };
      }
      deadline ??= Date.now() + WAKE_LIMIT_MS;
      stopWaiting ??= startWaiting();
      if (!(await serverAwake(deadline, stop))) {
        // A query that is no longer wanted
        request.signal.throwIfAborted();
        if (answer) return { answer, uncertain: true };
        throw failure;
      }
    }
  } finally {
    stopWaiting?.();
  }
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

/** Where each record can be read again: by itself, or in the list of its kind. */
const READ_ONE = /^\/api\/(entries|study\/notes)\/[^/]+/;
const READ_LIST =
  /^(\/api\/(?:metrics|kpis|abstinence\/trackers|study\/topics))\/([^/]+)/;

interface Save {
  request: Request;
  path: string;
  /** What tells saves of one record from the others. */
  record: string;
  sent: unknown;
  body: string | undefined;
  removes: boolean;
  /** Aborted when the save must not be sent again; `instead` then says what its caller gets. */
  stop: AbortController;
  instead: (() => Promise<Answer>) | undefined;
  started: boolean;
  /** The user of the page when it was made: it is never sent as another one. */
  user: string | undefined;
  /** What the saves that this one replaced had sent, when they may have been applied. */
  replaced: unknown[];
  result: Promise<Answer>;
  settle: (outcome: { result: Promise<Answer> }) => void;
}

// The quick log's entries, by id: a log is sent by date, but the same entry can also be edited
// and deleted by its id, and those saves must share its queue
const logDates = new Map<string, string>();

function learnLogEntry(path: string, answer: Answer) {
  if (path !== "/api/entries/log" || answer.status !== 200) return;
  const entry = parse(answer.body);
  if (!isObject(entry) || typeof entry.id !== "string") return;
  logDates.set(entry.id.toLowerCase(), String(entry.entry_date));
}

function recordOf(path: string, sent: unknown): string {
  // A create's client id is the record's id from its first attempt on
  if (isObject(sent) && typeof sent.id === "string") {
    return sent.id.toLowerCase();
  }
  if (path === "/api/entries/log" && isObject(sent)) {
    return `log:${String(sent.entry_date)}`;
  }
  // A lapse's create without an id also ends here, under its tracker: in order, at least
  const id = path.match(UUID)?.at(-1)?.toLowerCase();
  // Nothing to match it with: a record of its own
  if (id === undefined) return crypto.randomUUID();
  const date = logDates.get(id);
  if (date !== undefined) return `log:${date}`;
  // Its saves are already on their way: behind them
  if (queues.has(id)) return id;
  if (path.startsWith("/api/entries/")) {
    // A log on its way may have made this very entry, with an answer that is not here yet
    const known = new Set([...logDates.values()].map((day) => `log:${day}`));
    for (const record of queues.keys()) {
      if (record.startsWith("log:") && !known.has(record)) return record;
    }
  }
  return id;
}

async function toSave(request: Request): Promise<Save> {
  const path = new URL(request.url).pathname;
  const body = (await request.text()) || undefined;
  const sent = body === undefined ? undefined : parse(body);
  let settle!: Save["settle"];
  const result = new Promise<Answer>((resolve) => {
    settle = (outcome) => {
      resolve(outcome.result);
    };
  });
  return {
    request,
    path,
    record: recordOf(path, sent),
    sent,
    body,
    removes: request.method === "DELETE" || path.endsWith("/undo"),
    stop: new AbortController(),
    instead: undefined,
    started: false,
    user: currentUser,
    replaced: [],
    result,
    settle,
  };
}

// The saves of each record that have no answer yet: the first is being sent, the rest wait
const queues = new Map<string, Save[]>();

/** The save is not sent again. One that has not started is answered at once. */
function abandon(save: Save, instead: () => Promise<Answer>) {
  if (save.instead) return;
  save.instead = instead;
  save.stop.abort();
  if (!save.started) save.settle({ result: instead() });
}

function dropped(): Promise<Answer> {
  return Promise.reject(new Unreachable("dropped"));
}

/**
 * Sends no pending save again. Called when the session ends or may be another user's: a save
 * sent again would then be written to the wrong account.
 */
export function dropPendingSaves() {
  for (const queue of queues.values()) {
    for (const save of queue) abandon(save, dropped);
  }
}

// The page's user, from the answers of /me and login that pass here
let currentUser: string | undefined;
// Another tab has logged in, and /me has not told yet as whom
let userInDoubt = false;
// How many logins other tabs have told of: an answer of /me asked for before the last one was
// given to the cookie of before, and settles nothing
let loginsElsewhere = 0;
// /me has named another user: the page is about to reload, and what it shows is not theirs
let userChanged = false;
let onChanged: () => void = () => undefined;

/** Called when the session turns out to be another user's: the page must load again. */
export function onUserChanged(listener: () => void) {
  onChanged = listener;
}

function changeUser() {
  userChanged = true;
  dropPendingSaves();
  onChanged();
}

function endSession() {
  dropPendingSaves();
  currentUser = undefined;
}

function learnUser(answer: Answer, asked: number) {
  if (answer.status !== 200 || asked !== loginsElsewhere) return;
  const user = parse(answer.body);
  if (!isObject(user) || typeof user.id !== "string") return;
  if (currentUser !== undefined && currentUser !== user.id) {
    changeUser();
  }
  currentUser = user.id;
  userInDoubt = false;
}

/** Another tab has logged in: the cookie may be another user's before this page knows it. */
export function loginElsewhere() {
  userInDoubt = true;
  loginsElsewhere += 1;
  dropPendingSaves();
}

/**
 * Before a save is sent again, or while the user is in doubt: asks whose session it is. The
 * cookie can change in another tab while a save waits.
 */
async function checkUser(send: typeof fetch, save: Save, again: boolean) {
  if (!again && !userInDoubt) return;
  if (save.user === undefined) {
    // Made after the session had ended: nothing to compare the new one with
    if (!userInDoubt) return;
    dropPendingSaves();
    throw new Unreachable("the user is not known");
  }
  const url = new URL("/api/auth/me", save.request.url);
  const asked = loginsElsewhere;
  const answer = await attempt(send, new Request(url), undefined);
  // The save itself then gets the 401, which ends the session as always
  if (answer.status === 401) return;
  const user = parse(answer.body);
  if (answer.status !== 200 || !isObject(user)) {
    throw new Unreachable("the session could not be checked");
  }
  if (user.id !== save.user) {
    changeUser();
    throw new Unreachable("the session is another user's");
  }
  if (asked === loginsElsewhere) userInDoubt = false;
}

/** The id in a save's own path or body; none for a quick log, which has a date. */
function ownId({ path, sent }: Save): string | undefined {
  if (isObject(sent) && typeof sent.id === "string") {
    return sent.id.toLowerCase();
  }
  return path.match(UUID)?.at(-1)?.toLowerCase();
}

/** Whether a delete ends an older save of its queue: one of the same record. */
function deletes(save: Save, older: Save): boolean {
  if (older.path !== "/api/entries/log") return ownId(older) === ownId(save);
  // An entry that only may be the log's: the delete waits behind the log, and drops nothing
  return logDates.has(ownId(save) ?? "");
}

function enqueue(send: typeof fetch, save: Save): Promise<Answer> {
  const queue = queues.get(save.record) ?? [];
  for (const older of queue) {
    if (save.removes) {
      if (deletes(save, older)) abandon(older, dropped);
    } else if (
      older.path === save.path &&
      older.request.method === save.request.method &&
      // The form offers no draft for a lapse without a note, so a second lapse can come with
      // the first one's id: both count
      !(isCreate(save) && save.path.endsWith("/lapses")) &&
      covers(save.sent, older.sent)
    ) {
      if (older.started) save.replaced.push(older.sent, ...older.replaced);
      abandon(older, () => save.result);
    }
  }
  queue.push(save);
  if (!queues.has(save.record)) {
    queues.set(save.record, queue);
    void drain(send, save.record, queue);
  }
  return save.result;
}

async function drain(send: typeof fetch, record: string, queue: Save[]) {
  for (let save = queue[0]; save; save = queue[0]) {
    if (!save.instead) {
      save.started = true;
      // Not awaited: what replaces a save is behind it in this queue
      save.settle(await run(send, save));
    }
    queue.shift();
  }
  queues.delete(record);
}

/** Never rejects: the result holds the error, for the save's caller. */
async function run(
  send: typeof fetch,
  save: Save,
): Promise<{ result: Promise<Answer> }> {
  try {
    const createdBefore = isCreate(save) && wasSent(save);
    if (isCreate(save)) markSent(save);
    const { answer, uncertain } = await sendUntilAnswered(
      send,
      save.request,
      save.stop.signal,
      save.body,
      (again) => checkUser(send, save, again),
    );
    learnLogEntry(save.path, answer);
    if (save.removes && (answer.status === 204 || answer.status === 404)) {
      logDates.delete(ownId(save) ?? "");
    }
    if (UNAVAILABLE.has(answer.status) && save.instead) {
      return { result: save.instead() };
    }
    if (answer.status === 401) endSession();
    let better: Answer | undefined;
    if (createdBefore && answer.status === 201) {
      better = await createApart(send, save, answer);
    } else if (uncertain || save.replaced.length > 0) {
      better = await alreadyApplied(send, save, answer.status, uncertain);
    }
    return { result: Promise.resolve(better ?? answer) };
  } catch (error) {
    const failure = error instanceof Error ? error : new Unreachable(error);
    return { result: save.instead?.() ?? Promise.reject(failure) };
  }
}

function isCreate({ request: { method }, path, sent }: Save): boolean {
  return (
    method === "POST" &&
    CREATE.test(path) &&
    isObject(sent) &&
    typeof sent.id === "string"
  );
}

// The ids whose create was sent, also before a reload or in another tab, as the drafts that
// hold them. Ids only, never what was sent. Forgotten at logout, with the drafts
const SENT_PREFIX = "create-sent:";
const sentIds = new Set<string>();

/** With the user, as a draft's key: another user's logout must not forget it. */
function sentKey({ user, record }: Save): string {
  return `${SENT_PREFIX}${user ?? ""}:${record}`;
}

function markSent(save: Save) {
  const key = sentKey(save);
  sentIds.add(key);
  try {
    localStorage.setItem(key, "1");
  } catch {
    // Blocked or full: known until the reload
  }
}

function forgetSent(user: string | undefined) {
  const prefix = `${SENT_PREFIX}${user ?? ""}:`;
  sentIds.clear();
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(prefix)) localStorage.removeItem(key);
    }
  } catch {
    // Blocked: there was nothing to forget
  }
}

function wasSent(save: Save): boolean {
  const key = sentKey(save);
  if (sentIds.has(key)) return true;
  try {
    return localStorage.getItem(key) !== null;
  } catch {
    return false;
  }
}

const CREATE =
  /^\/api\/(entries|study\/notes|study\/topics|metrics|kpis|abstinence\/trackers|abstinence\/trackers\/[^/]+\/lapses)$/;

/** The same id for the same text under the same used id: sent twice, it is stored once. */
async function derivedId(id: string, body: string): Promise<string> {
  const text = new TextEncoder().encode(`${id}:${body}`);
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", text));
  const hex = [...hash.slice(0, 16)]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
  // Version 8, a hash of one's own, and the usual variant
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-8${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20)}`;
}

/**
 * A create sent before with the same id is answered with the row stored then, whatever this
 * one says. When that row is not what was sent, the text is stored as a record of its own:
 * neither lost while it is reported as saved, nor written over a row that may be another
 * record or have been edited since. Undefined when the row holds what was sent.
 */
async function createApart(
  send: typeof fetch,
  save: Save,
  created: Answer,
): Promise<Answer | undefined> {
  if (!isObject(save.sent)) return undefined;
  const row = parse(created.body);
  const values: Record<string, unknown> = { ...save.sent };
  delete values.id;
  // A metric that the text does not have must not be in the row either
  const metrics =
    isObject(row) && isObject(row.metrics) && isObject(values.metrics)
      ? {
          ...Object.fromEntries(
            Object.keys(row.metrics).map((id) => [id, null] as const),
          ),
          ...values.metrics,
        }
      : undefined;
  if (holds(row, metrics ? { ...values, metrics } : values)) return undefined;
  const id = await derivedId(save.record, save.body ?? "");
  const sent = { ...values, id };
  return sendAgain(send, { ...save, sent, body: JSON.stringify(sent) });
}

async function sendAgain(send: typeof fetch, save: Save): Promise<Answer> {
  const { answer, uncertain } = await sendUntilAnswered(
    send,
    save.request,
    save.stop.signal,
    save.body,
    (again) => checkUser(send, save, again),
  );
  if (!uncertain) return answer;
  // Without what it replaced: that was looked at already, and it must end
  const last = { ...save, replaced: [] };
  return (await alreadyApplied(send, last, answer.status, true)) ?? answer;
}

/** Where the record of a PUT, a PATCH or a quick log can be read again. */
function readPath({ request: { method }, path, sent }: Save): string | null {
  if (path === "/api/entries/log" && isObject(sent)) {
    return `${path}?date=${encodeURIComponent(String(sent.entry_date))}`;
  }
  if (method !== "PUT" && method !== "PATCH") return null;
  const one = READ_ONE.exec(path);
  if (one) return one[0];
  const list = READ_LIST.exec(path);
  return list?.[1] ? `${list[1]}?include_archived=true` : null;
}

/**
 * A refusal after an attempt without an answer can come from that attempt's own change: a
 * record already deleted, a note whose updated_at has moved. The answer to give instead, or
 * undefined when the refusal stands.
 */
async function alreadyApplied(
  send: typeof fetch,
  save: Save,
  status: number,
  uncertain: boolean,
): Promise<Answer | undefined> {
  if (save.removes) {
    return status === 404 && uncertain
      ? { status: 204, headers: new Headers(), body: new ArrayBuffer(0) }
      : undefined;
  }
  if (status !== 404 && status !== 409) return undefined;
  const path = readPath(save);
  if (path === null) return undefined;
  try {
    const { answer } = await sendUntilAnswered(
      send,
      new Request(new URL(path, save.request.url)),
      save.stop.signal,
    );
    if (answer.status !== 200) return undefined;
    const read = parse(answer.body);
    const record = Array.isArray(read)
      ? (read as unknown[]).find(
          (row) => isObject(row) && row.id === save.record,
        )
      : read;
    if (holds(record, save.sent)) return jsonAnswer(record);
    if (
      isObject(record) &&
      isObject(save.sent) &&
      "updated_at" in save.sent &&
      save.replaced.some((older) => holds(record, older))
    ) {
      // The note was changed by the save that this one replaced, not by someone else
      const sent = { ...save.sent, updated_at: record.updated_at };
      return await sendAgain(send, {
        ...save,
        sent,
        body: JSON.stringify(sent),
      });
    }
    return undefined;
  } catch {
    // Not known: the refusal stands, and the form keeps its draft
    return undefined;
  }
}

/** A create without a client id would be stored twice. */
function canRepeat(method: string, path: string, sent: unknown): boolean {
  return (
    method !== "POST" ||
    path === "/api/entries/log" ||
    /\/(void|unvoid|undo|move)$/.test(path) ||
    (isObject(sent) && typeof sent.id === "string")
  );
}

// Reading a body takes a moment: one after the other, so the saves keep their order
let arrival: Promise<unknown> = Promise.resolve();

export function resilientFetch(timeoutMs: number): typeof fetch {
  const send = fetchWithTimeout(timeoutMs);
  return async (input, init) => {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    const asked = loginsElsewhere;
    if (SENT_ONCE.has(path)) {
      // Another user may be logging in
      if (path === "/api/auth/login") dropPendingSaves();
      const answer = await attempt(send, request, undefined);
      if (path === "/api/auth/login" && answer.status === 200) {
        // This tab's own login: the page starts again with this user
        currentUser = undefined;
        userChanged = false;
        learnUser(answer, asked);
      }
      if (path === "/api/auth/logout" && answer.status === 204) {
        forgetSent(currentUser);
        endSession();
      }
      return toResponse(answer);
    }
    if (request.method === "GET") {
      const { answer } = await sendUntilAnswered(send, request, request.signal);
      if (answer.status === 401) endSession();
      if (path === "/api/auth/me") learnUser(answer, asked);
      learnLogEntry(path, answer);
      return toResponse(answer);
    }
    if (userChanged) throw new Unreachable("the session is another user's");
    const turn = arrival.then(() => toSave(request));
    arrival = turn.catch(() => undefined);
    const save = await turn;
    if (!canRepeat(request.method, path, save.sent)) {
      return toResponse(await attempt(send, request, save.body));
    }
    return toResponse(await enqueue(send, save));
  };
}
