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
        await before?.(deadline !== undefined);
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
  return date === undefined ? id : `log:${date}`;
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

function learnUser(answer: Answer) {
  if (answer.status !== 200) return;
  const user = parse(answer.body);
  if (!isObject(user) || typeof user.id !== "string") return;
  currentUser = user.id;
  userInDoubt = false;
}

/** Another tab has logged in: the cookie may be another user's before this page knows it. */
export function loginElsewhere() {
  userInDoubt = true;
  dropPendingSaves();
}

/**
 * Before a save is sent again, or while the user is in doubt: asks whose session it is. The
 * cookie can change in another tab while a save waits.
 */
async function checkUser(send: typeof fetch, save: Save, again: boolean) {
  if (save.user === undefined || (!again && !userInDoubt)) return;
  const url = new URL("/api/auth/me", save.request.url);
  const answer = await attempt(send, new Request(url), undefined);
  // The save itself then gets the 401, which ends the session as always
  if (answer.status === 401) return;
  const user = parse(answer.body);
  if (answer.status !== 200 || !isObject(user)) {
    throw new Unreachable("the session could not be checked");
  }
  if (user.id !== save.user) {
    dropPendingSaves();
    throw new Unreachable("the session is another user's");
  }
  userInDoubt = false;
}

function enqueue(send: typeof fetch, save: Save): Promise<Answer> {
  const queue = queues.get(save.record) ?? [];
  for (const older of queue) {
    if (save.removes) {
      abandon(older, dropped);
    } else if (
      older.path === save.path &&
      older.request.method === save.request.method &&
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
    const createdBefore = isCreate(save) && wasSent(save.record);
    if (isCreate(save)) markSent(save.record);
    const { answer, uncertain } = await sendUntilAnswered(
      send,
      save.request,
      save.stop.signal,
      save.body,
      (again) => checkUser(send, save, again),
    );
    learnLogEntry(save.path, answer);
    if (UNAVAILABLE.has(answer.status) && save.instead) {
      return { result: save.instead() };
    }
    if (answer.status === 401) dropPendingSaves();
    let better: Answer | undefined;
    if (createdBefore && answer.status === 201) {
      better = await updateCreated(send, save, answer);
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
    CREATE.some(([route]) => route.test(path)) &&
    isObject(sent) &&
    typeof sent.id === "string"
  );
}

// The ids whose create was sent, also before a reload. Ids only, never what was sent
const SENT_PREFIX = "create-sent:";
const sentIds = new Set<string>();

function markSent(id: string) {
  sentIds.add(id);
  try {
    sessionStorage.setItem(SENT_PREFIX + id, "1");
  } catch {
    // Blocked or full: known until the reload
  }
}

function wasSent(id: string): boolean {
  if (sentIds.has(id)) return true;
  try {
    return sessionStorage.getItem(SENT_PREFIX + id) !== null;
  } catch {
    return false;
  }
}

/** Each create's route, its update, and the fields that an update cannot change. */
const CREATE: [RegExp, "PUT" | "PATCH", string, string[]][] = [
  [/^\/api\/entries$/, "PUT", "/api/entries", []],
  [/^\/api\/study\/notes$/, "PUT", "/api/study/notes", []],
  [/^\/api\/study\/topics$/, "PATCH", "/api/study/topics", ["parent_id"]],
  [/^\/api\/metrics$/, "PATCH", "/api/metrics", ["key", "kind"]],
  [/^\/api\/kpis$/, "PATCH", "/api/kpis", ["metric_id"]],
  [/^\/api\/abstinence\/trackers$/, "PATCH", "/api/abstinence/trackers", []],
  [
    /^\/api\/abstinence\/trackers\/[^/]+\/lapses$/,
    "PATCH",
    "/api/abstinence/lapses",
    [],
  ],
];

/**
 * A create sent before with the same id is answered with the row stored then, whatever this
 * one says. When the text has changed since, the row is updated: it must not be reported as
 * saved while the new text is lost. Undefined when the row holds what was sent.
 */
async function updateCreated(
  send: typeof fetch,
  save: Save,
  created: Answer,
): Promise<Answer | undefined> {
  const row = parse(created.body);
  const route = CREATE.find(([pattern]) => pattern.test(save.path));
  if (!route || !isObject(row) || !isObject(save.sent)) return undefined;
  const [, method, base, fixed] = route;
  const changes = Object.fromEntries(
    Object.entries(save.sent).filter(([name]) => name !== "id"),
  );
  if (isObject(row.metrics) && isObject(changes.metrics)) {
    // A create without a metric means none; an update without it would keep the old value
    const none = Object.keys(row.metrics).map((id) => [id, null] as const);
    changes.metrics = { ...Object.fromEntries(none), ...changes.metrics };
  }
  if (holds(row, changes)) return undefined;
  for (const name of fixed) {
    if (!holds(row, { [name]: changes[name] ?? null })) {
      // Another record under a used id: refused, so the form keeps its text
      return jsonAnswer({ detail: "id_taken" }, 409);
    }
    Reflect.deleteProperty(changes, name);
  }
  if (base === "/api/study/notes") changes.updated_at = row.updated_at;
  const body = JSON.stringify(changes);
  const update: Save = {
    ...save,
    path: `${base}/${save.record}`,
    request: new Request(new URL(`${base}/${save.record}`, save.request.url), {
      method,
      headers: { "Content-Type": "application/json" },
      body,
    }),
    sent: changes,
    body,
  };
  return sendUpdate(send, update);
}

async function sendUpdate(send: typeof fetch, save: Save): Promise<Answer> {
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
      return await sendUpdate(send, {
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
    if (SENT_ONCE.has(path)) {
      // Another user may be logging in
      if (path === "/api/auth/login") dropPendingSaves();
      const answer = await attempt(send, request, undefined);
      if (path === "/api/auth/login") learnUser(answer);
      if (path === "/api/auth/logout" && answer.status === 204) {
        dropPendingSaves();
        currentUser = undefined;
      }
      return toResponse(answer);
    }
    if (request.method === "GET") {
      const { answer } = await sendUntilAnswered(send, request, request.signal);
      if (answer.status === 401) dropPendingSaves();
      if (path === "/api/auth/me") learnUser(answer);
      learnLogEntry(path, answer);
      return toResponse(answer);
    }
    const turn = arrival.then(() => toSave(request));
    arrival = turn.catch(() => undefined);
    const save = await turn;
    if (!canRepeat(request.method, path, save.sent)) {
      return toResponse(await attempt(send, request, save.body));
    }
    return toResponse(await enqueue(send, save));
  };
}
