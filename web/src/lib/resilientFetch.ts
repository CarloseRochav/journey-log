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

function jsonAnswer(record: unknown): Answer {
  return {
    status: 200,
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
): Promise<Outcome> {
  let deadline: number | undefined;
  let stopWaiting: (() => void) | undefined;
  try {
    for (;;) {
      let answer: Answer | undefined;
      let failure: unknown;
      try {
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
  result: Promise<Answer>;
  settle: (outcome: { result: Promise<Answer> }) => void;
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
  const id = path.match(UUID)?.at(-1);
  // Nothing to match it with: a record of its own
  return id?.toLowerCase() ?? crypto.randomUUID();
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
    const { answer, uncertain } = await sendUntilAnswered(
      send,
      save.request,
      save.stop.signal,
      save.body,
    );
    if (UNAVAILABLE.has(answer.status) && save.instead) {
      return { result: save.instead() };
    }
    if (answer.status === 401) dropPendingSaves();
    const applied = uncertain
      ? await alreadyApplied(send, save, answer.status)
      : undefined;
    return { result: Promise.resolve(applied ?? answer) };
  } catch (error) {
    const failure = error instanceof Error ? error : new Unreachable(error);
    return { result: save.instead?.() ?? Promise.reject(failure) };
  }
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
): Promise<Answer | undefined> {
  if (save.removes) {
    return status === 404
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
    return holds(record, save.sent) ? jsonAnswer(record) : undefined;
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
      const response = await send(request);
      if (path === "/api/auth/logout" && response.ok) dropPendingSaves();
      return response;
    }
    if (request.method === "GET") {
      const { answer } = await sendUntilAnswered(send, request, request.signal);
      if (answer.status === 401) dropPendingSaves();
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
