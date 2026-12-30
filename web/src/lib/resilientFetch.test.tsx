// Waiting and retrying (spec 09, slice 04), against a stubbed network and a fake clock.
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../app";
import { client } from "../client/client.gen";
import { Unreachable } from "./api";
import { covers, holds } from "./holds";
import {
  dropPendingSaves,
  loginElsewhere,
  onUserChanged,
  resilientFetch,
} from "./resilientFetch";
import { isWaking } from "./waking";

const ID = "00000000-0000-4000-8000-0000000000a1";
const NOTE = `/api/study/notes/${ID}`;
const ENTRY = `/api/entries/${ID}`;

type Answer = () => Response | Promise<Response>;
interface Sent {
  call: string;
  body: unknown;
}

let sent: Sent[];
let answers: Record<string, Answer[]>;
let healthy: boolean;

const lost: Answer = () => Promise.reject(new TypeError("Failed to fetch"));
const json =
  (body: unknown, status = 200): Answer =>
  () =>
    Response.json(body, { status });
const gone = json({ detail: "not_found" }, 404);
const done: Answer = () => new Response(null, { status: 204 });

/** An answer that the test gives when it wants. */
function held() {
  let give!: (answer: Answer) => void;
  const later = new Promise<Answer>((resolve) => {
    give = resolve;
  });
  return { answer: () => later.then((answer) => answer()), give };
}

const api = resilientFetch(15_000);

function send(method: string, path: string, body?: unknown) {
  const result = api(new URL(path, location.href), {
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  // Looked at later: until then it is not an unhandled rejection
  result.catch(() => undefined);
  return result;
}

const calls = () => sent.map(({ call }) => call);
// Before the clock is faked
const realTimeout = globalThis.setTimeout;

/** Reading a body takes real turns of the event loop, before and after the clock moves. */
async function turns() {
  for (let turn = 0; turn < 3; turn++) {
    await new Promise((resolve) => realTimeout(resolve, 0));
  }
}
const tick = (ms = 0) =>
  act(async () => {
    await turns();
    // In steps: what one timer starts can set the next one
    for (let left = ms; left > 0; left -= 1_000) {
      await vi.advanceTimersByTimeAsync(Math.min(left, 1_000));
      await turns();
    }
  });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  sent = [];
  answers = {};
  healthy = true;
  vi.stubGlobal(
    "Request",
    class extends Request {
      constructor(input: RequestInfo | URL, init?: RequestInit) {
        super(
          typeof input === "string" ? new URL(input, location.href) : input,
          init,
        );
      }
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const { pathname, search } = new URL(request.url);
      if (pathname === "/api/health") {
        return healthy
          ? Response.json({ status: "ok", db: "ok" })
          : Response.json({ status: "degraded" }, { status: 503 });
      }
      const call = `${request.method} ${pathname}${search}`;
      const text = await request.text();
      sent.push({ call, body: text ? (JSON.parse(text) as unknown) : null });
      const queue = answers[call];
      const answer = queue && queue.length > 1 ? queue.shift() : queue?.[0];
      return answer ? answer() : new Response(null, { status: 500 });
    }),
  );
});

afterEach(async () => {
  dropPendingSaves();
  await tick(3_000);
  expect(isWaking()).toBe(false);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("waiting", () => {
  it.each<[string, Answer]>([
    ["no answer", lost],
    ["a 502", json({ detail: "unavailable" }, 502)],
    ["a 503", json({ detail: "unavailable" }, 503)],
    ["a proxy's 504", () => new Response("<html>", { status: 504 })],
  ])("polls health after %s and sends again when it is ok", async (_, bad) => {
    healthy = false;
    answers["GET /api/tags"] = [bad, json(["a"])];
    const result = send("GET", "/api/tags");
    await tick(7_000);
    expect(isWaking()).toBe(true);
    expect(calls()).toHaveLength(1);
    healthy = true;
    await tick(3_000);
    expect(await (await result).json()).toEqual(["a"]);
    expect(isWaking()).toBe(false);
  });

  it("gives the error after 90 s", async () => {
    healthy = false;
    answers["GET /api/tags"] = [lost];
    const settled = vi.fn();
    const result = send("GET", "/api/tags");
    result.catch(settled);
    await tick(89_000);
    expect(settled).not.toHaveBeenCalled();
    await tick(1_500);
    await expect(result).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toHaveLength(1);
  });

  it("still polls after the clock was set back", async () => {
    answers["GET /api/tags"] = [lost, json([]), lost, json([])];
    await Promise.all([send("GET", "/api/tags"), tick(1_000)]);
    vi.setSystemTime(Date.now() - 3_600_000);
    const result = send("GET", "/api/tags");
    await tick(4_000);
    expect((await result).status).toBe(200);
  });

  it("stops when the query is no longer wanted", async () => {
    healthy = false;
    answers["GET /api/tags"] = [lost];
    const cancel = new AbortController();
    const result = api(new URL("/api/tags", location.href), {
      signal: cancel.signal,
    });
    result.catch(() => undefined);
    await tick(1_000);
    cancel.abort();
    await tick();
    await expect(result).rejects.toHaveProperty("name", "AbortError");
    expect(isWaking()).toBe(false);
  });

  it.each(["/api/auth/login", "/api/auth/logout"])(
    "never sends %s again",
    async (path) => {
      answers[`POST ${path}`] = [lost];
      const result = send("POST", path, {});
      await tick(100_000);
      await expect(result).rejects.toBeInstanceOf(Unreachable);
      expect(calls()).toEqual([`POST ${path}`]);
    },
  );

  it("does not repeat a create without a client id", async () => {
    answers["POST /api/kpis"] = [lost];
    const result = send("POST", "/api/kpis", { name: "x" });
    await tick(100_000);
    await expect(result).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toHaveLength(1);
  });

  it("shows the message in the app, also during the first load", async () => {
    vi.stubGlobal("scrollTo", vi.fn());
    vi.stubGlobal("matchMedia", () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    client.setConfig({ fetch: resilientFetch(15_000) });
    healthy = false;
    answers["GET /api/auth/me"] = [
      lost,
      json({ detail: "not_authenticated" }, 401),
    ];
    const app = createApp(createMemoryHistory({ initialEntries: ["/"] }));
    render(
      <QueryClientProvider client={app.queryClient}>
        <RouterProvider router={app.router} />
      </QueryClientProvider>,
    );
    await tick(2_000);
    expect(screen.queryByText("Waking up the server…")).not.toBeNull();
    healthy = true;
    await tick(5_000);
    expect(screen.queryByText("Waking up the server…")).toBeNull();
    expect(screen.queryByRole("button", { name: "Log in" })).not.toBeNull();
  });
});

describe("saves of one record", () => {
  it("arrive in the order they were made", async () => {
    const first = held();
    answers[`PUT ${ENTRY}`] = [first.answer, json({ title: "b" })];
    const a = send("PUT", ENTRY, { title: "a" });
    const b = send("PUT", ENTRY, { title: "b" });
    await tick();
    expect(sent.map(({ body }) => body)).toEqual([{ title: "a" }]);
    first.give(json({ title: "a" }));
    await tick();
    expect(sent.map(({ body }) => body)).toEqual([
      { title: "a" },
      { title: "b" },
    ]);
    expect(await (await a).json()).toEqual({ title: "a" });
    expect(await (await b).json()).toEqual({ title: "b" });
  });

  it("never sends a replaced one again, and gives it the newer answer", async () => {
    healthy = false;
    answers[`PUT ${ENTRY}`] = [lost, json({ title: "b" })];
    const a = send("PUT", ENTRY, { title: "a" });
    await tick(1_000);
    const b = send("PUT", ENTRY, { title: "b" });
    await tick();
    healthy = true;
    await tick(100_000);
    expect(sent.map(({ body }) => body)).toEqual([
      { title: "a" },
      { title: "b" },
    ]);
    expect(await (await a).json()).toEqual({ title: "b" });
    expect(await (await b).json()).toEqual({ title: "b" });
  });

  it("drops a replaced one that fails while it is being sent", async () => {
    const first = held();
    answers[`PUT ${ENTRY}`] = [first.answer, json({ title: "b" })];
    const a = send("PUT", ENTRY, { title: "a" });
    const b = send("PUT", ENTRY, { title: "b" });
    await tick();
    first.give(lost);
    await tick(10_000);
    expect(calls()).toHaveLength(2);
    expect((await a).status).toBe(200);
    expect((await b).status).toBe(200);
  });

  it("keeps an older one with a field that the newer one lacks", async () => {
    healthy = false;
    const path = `/api/metrics/${ID}`;
    answers[`PATCH ${path}`] = [lost, json({})];
    void send("PATCH", path, { name: "Sleep" });
    void send("PATCH", path, { show_on_dashboard: true });
    await tick();
    healthy = true;
    await tick(10_000);
    expect(sent.map(({ body }) => body)).toEqual([
      { name: "Sleep" },
      { name: "Sleep" },
      { show_on_dashboard: true },
    ]);
  });

  it("are not held up by another record", async () => {
    const other = "/api/entries/00000000-0000-4000-8000-0000000000a2";
    const first = held();
    answers[`PUT ${ENTRY}`] = [first.answer];
    answers[`PUT ${other}`] = [json({})];
    void send("PUT", ENTRY, {});
    const second = send("PUT", other, {});
    await tick();
    expect((await second).status).toBe(200);
    first.give(json({}));
  });

  it("are dropped by a delete, its create included", async () => {
    healthy = false;
    answers["POST /api/entries"] = [lost];
    answers[`DELETE ${ENTRY}`] = [done];
    const create = send("POST", "/api/entries", { id: ID });
    const save = send("PUT", ENTRY, { title: "a" });
    await tick(1_000);
    const remove = send("DELETE", ENTRY);
    healthy = true;
    await tick(100_000);
    expect(calls()).toEqual(["POST /api/entries", `DELETE ${ENTRY}`]);
    await expect(create).rejects.toBeInstanceOf(Unreachable);
    await expect(save).rejects.toBeInstanceOf(Unreachable);
    expect((await remove).status).toBe(204);
  });

  it.each<[string, () => Promise<unknown>]>([
    [
      "a logout",
      () => {
        answers["POST /api/auth/logout"] = [done];
        return send("POST", "/api/auth/logout");
      },
    ],
    [
      "a login",
      () => {
        answers["POST /api/auth/login"] = [json({})];
        return send("POST", "/api/auth/login", {});
      },
    ],
    [
      "a 401",
      () => {
        answers["GET /api/tags"] = [json({ detail: "not_authenticated" }, 401)];
        return send("GET", "/api/tags");
      },
    ],
  ])("are not sent again after %s", async (_, end) => {
    healthy = false;
    answers["POST /api/entries"] = [lost, json({}, 201)];
    const create = send("POST", "/api/entries", { id: ID });
    await tick(1_000);
    await end();
    healthy = true;
    await tick(100_000);
    expect(calls().filter((call) => call === "POST /api/entries")).toHaveLength(
      1,
    );
    await expect(create).rejects.toBeInstanceOf(Unreachable);
  });
});

describe("a refusal after a lost answer", () => {
  const stale = json({ detail: "stale_note" }, 409);
  const body = { body: "mine", minutes: null, updated_at: "old" };

  it("counts as saved when the note holds what was sent", async () => {
    const note = { id: ID, body: "mine", minutes: null, updated_at: "new" };
    answers[`PUT ${NOTE}`] = [lost, stale];
    answers[`GET ${NOTE}`] = [json(note)];
    const result = send("PUT", NOTE, body);
    await tick(5_000);
    expect((await result).status).toBe(200);
    expect(await (await result).json()).toEqual(note);
  });

  it("stands when the note holds something else", async () => {
    answers[`PUT ${NOTE}`] = [lost, stale];
    answers[`GET ${NOTE}`] = [json({ id: ID, body: "theirs", minutes: null })];
    const result = send("PUT", NOTE, body);
    await tick(5_000);
    expect((await result).status).toBe(409);
  });

  it("is not checked when no answer was lost", async () => {
    answers[`PUT ${NOTE}`] = [stale];
    const result = send("PUT", NOTE, body);
    await tick(5_000);
    expect((await result).status).toBe(409);
    expect(calls()).toEqual([`PUT ${NOTE}`]);
  });

  it("finds a record without a route of its own in its list", async () => {
    const path = `/api/metrics/${ID}`;
    answers[`PATCH ${path}`] = [lost, json({ detail: "x" }, 409)];
    answers["GET /api/metrics?include_archived=true"] = [
      json([{ id: "other" }, { id: ID, name: "Sleep" }]),
    ];
    const result = send("PATCH", path, { name: "Sleep" });
    await tick(5_000);
    expect((await result).status).toBe(200);
  });

  it("checks a quick log by its date", async () => {
    const log = { entry_date: "2026-12-30", metrics: { [ID]: 3 } };
    answers["POST /api/entries/log"] = [
      lost,
      json({ detail: "entry_locked" }, 409),
    ];
    answers["GET /api/entries/log?date=2026-12-30"] = [json(log)];
    const result = send("POST", "/api/entries/log", log);
    await tick(5_000);
    expect((await result).status).toBe(200);
  });

  it.each([
    ["DELETE", ENTRY],
    ["POST", `/api/abstinence/lapses/${ID}/undo`],
  ])("a 404 counts as done: %s %s", async (method, path) => {
    answers[`${method} ${path}`] = [lost, gone];
    const result = send(method, path);
    await tick(5_000);
    expect((await result).status).toBe(204);
  });

  it("a delete's first 404 stands", async () => {
    answers[`DELETE ${ENTRY}`] = [gone];
    const result = send("DELETE", ENTRY);
    await tick();
    expect((await result).status).toBe(404);
  });
});

describe("a create sent again with other text", () => {
  const path = "/api/study/notes";
  const note = (id: string, body: string) => ({ id, topic_id: "t", body });
  const bodies = () => sent.map(({ body }) => body as { id: string });

  /** Answers as the API does: the stored row for a known id, else the new one. */
  function store(route: string) {
    const rows = new Map<string, unknown>();
    const answer = async (request: Request) => {
      const body = (await request.clone().json()) as { id: string };
      if (!rows.has(body.id)) rows.set(body.id, body);
      return Response.json(rows.get(body.id), { status: 201 });
    };
    const normal = globalThis.fetch as unknown as (
      request: Request,
    ) => Promise<Response>;
    vi.stubGlobal("fetch", async (request: Request) => {
      if (!request.url.endsWith(route)) return normal(request);
      const stored = await answer(request);
      await normal(request);
      return stored;
    });
    return rows;
  }

  it("is stored apart, once, and never over the first", async () => {
    const rows = store(path);
    const id = crypto.randomUUID();
    await Promise.all([send("POST", path, note(id, "one")), tick()]);
    const second = send("POST", path, note(id, "two"));
    await tick();
    const third = send("POST", path, note(id, "two"));
    await tick();
    expect(await (await second).json()).toHaveProperty("body", "two");
    expect(await (await third).json()).toHaveProperty("body", "two");
    expect(rows.get(id)).toEqual(note(id, "one"));
    expect(rows.size).toBe(2);
    expect([...rows.keys()][1]).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-8[0-9a-f]{3}-a[0-9a-f]{3}-[0-9a-f]{12}$/,
    );
  });

  it("is seen also after a reload or in another tab", async () => {
    store(path);
    const id = crypto.randomUUID();
    await Promise.all([send("POST", path, note(id, "one")), tick()]);
    vi.resetModules();
    const fresh = await import("./resilientFetch");
    const again = fresh.resilientFetch(15_000)(new URL(path, location.href), {
      method: "POST",
      body: JSON.stringify(note(id, "two")),
    });
    await tick();
    expect(await (await again).json()).toHaveProperty("body", "two");
  });

  it("is not sent apart when the row holds it", async () => {
    store(path);
    const id = crypto.randomUUID();
    await Promise.all([send("POST", path, note(id, "one")), tick()]);
    await Promise.all([send("POST", path, note(id, "one")), tick()]);
    expect(bodies().map((body) => body.id)).toEqual([id, id]);
  });

  it("sees a metric that the new text no longer has", async () => {
    const rows = store("/api/entries");
    const entry = { id: crypto.randomUUID(), title: "a", metrics: { m: 7 } };
    await Promise.all([send("POST", "/api/entries", entry), tick()]);
    await Promise.all([
      send("POST", "/api/entries", { ...entry, metrics: {} }),
      tick(),
    ]);
    expect(rows.size).toBe(2);
  });

  it("keeps two lapses that were logged with one id", async () => {
    const route = "/api/abstinence/trackers/t/lapses";
    const rows = store(route);
    const id = crypto.randomUUID();
    const first = send("POST", route, { id, lapse_time: "10:00" });
    const second = send("POST", route, { id, lapse_time: "11:00" });
    await tick();
    expect(await (await first).json()).toHaveProperty("lapse_time", "10:00");
    expect(await (await second).json()).toHaveProperty("lapse_time", "11:00");
    expect(rows.size).toBe(2);
  });

  it("forgets the ids at logout", async () => {
    answers["POST /api/auth/logout"] = [done];
    store(path);
    const id = crypto.randomUUID();
    await Promise.all([send("POST", path, note(id, "one")), tick()]);
    expect(localStorage.getItem(`create-sent::${id}`)).not.toBeNull();
    await Promise.all([send("POST", "/api/auth/logout"), tick()]);
    expect(localStorage.getItem(`create-sent::${id}`)).toBeNull();
  });
});

describe("the quick log's entry", () => {
  const log = { entry_date: "2026-12-30", metrics: { m: 3 } };
  const id = "00000000-0000-4000-8000-0000000000d1";

  beforeEach(async () => {
    answers["GET /api/entries/log?date=2026-12-30"] = [json({ ...log, id })];
    await Promise.all([
      send("GET", "/api/entries/log?date=2026-12-30"),
      tick(),
    ]);
    sent = [];
    healthy = false;
    answers["POST /api/entries/log"] = [lost, json({ ...log, id })];
  });

  it("is not brought back by a log that waits when it is deleted", async () => {
    answers[`DELETE /api/entries/${id}`] = [done];
    const waiting = send("POST", "/api/entries/log", log);
    await tick(1_000);
    const remove = send("DELETE", `/api/entries/${id}`);
    healthy = true;
    await tick(10_000);
    expect(calls()).toEqual([
      "POST /api/entries/log",
      `DELETE /api/entries/${id}`,
    ]);
    await expect(waiting).rejects.toBeInstanceOf(Unreachable);
    expect((await remove).status).toBe(204);
  });

  it("is edited after the log that was made before", async () => {
    answers[`PUT /api/entries/${id}`] = [json({ id })];
    void send("POST", "/api/entries/log", log);
    await tick(1_000);
    void send("PUT", `/api/entries/${id}`, { metrics: { m: 4 } });
    healthy = true;
    await tick(10_000);
    expect(calls()).toEqual([
      "POST /api/entries/log",
      "POST /api/entries/log",
      `PUT /api/entries/${id}`,
    ]);
  });
});

it.each([
  ["its own entry", "d2"],
  ["another entry", "d3"],
])("the day's first quick log waits before a delete of %s", async (_, end) => {
  const entry = `/api/entries/00000000-0000-4000-8000-0000000000${end}`;
  const first = held();
  const body = { entry_date: `2026-12-2${end.slice(1)}`, metrics: { m: 3 } };
  const id = "00000000-0000-4000-8000-0000000000d2";
  answers["POST /api/entries/log"] = [first.answer, json({ ...body, id })];
  answers[`DELETE ${entry}`] = [done];
  const log = send("POST", "/api/entries/log", body);
  await tick();
  const remove = send("DELETE", entry);
  first.give(lost);
  await tick(10_000);
  // The log is stored, and a delete of its entry comes after it
  expect((await log).status).toBe(200);
  expect((await remove).status).toBe(204);
  expect(calls()).toEqual([
    "POST /api/entries/log",
    "POST /api/entries/log",
    `DELETE ${entry}`,
  ]);
});

describe("another user's session", () => {
  const me = (id: string) => json({ id, email: "x", timezone: "Etc/UTC" });
  const changed = vi.fn();

  beforeEach(async () => {
    answers["POST /api/auth/login"] = [me("a")];
    answers["GET /api/auth/me"] = [me("a")];
    await Promise.all([send("POST", "/api/auth/login", {}), tick()]);
    changed.mockClear();
    onUserChanged(changed);
    sent = [];
  });

  afterEach(async () => {
    answers["POST /api/auth/logout"] = [done];
    await Promise.all([send("POST", "/api/auth/logout"), tick()]);
  });

  it("never gets a save that waited, also without an announcement", async () => {
    answers["GET /api/auth/me"] = [me("b")];
    answers["POST /api/kpis"] = [lost, json({}, 201)];
    const id = crypto.randomUUID();
    const result = send("POST", "/api/kpis", { id });
    await tick(100_000);
    await expect(result).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toEqual(["POST /api/kpis", "GET /api/auth/me"]);

    // The page loads again; until then no save leaves it
    expect(changed).toHaveBeenCalled();
    const again = send("POST", "/api/kpis", { id });
    await tick();
    await expect(again).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toHaveLength(2);
    answers["POST /api/auth/login"] = [me("a")];
    await Promise.all([send("POST", "/api/auth/login", {}), tick()]);
  });

  it("never gets a save made after a login in another tab", async () => {
    loginElsewhere();
    answers["GET /api/auth/me"] = [lost, me("b")];
    const result = send("PUT", ENTRY, { title: "a" });
    await tick(100_000);
    await expect(result).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).not.toContain(`PUT ${ENTRY}`);
  });

  it("never gets a save that was dropped while /me was being asked", async () => {
    const check = held();
    answers["GET /api/auth/me"] = [check.answer, me("b")];
    answers["POST /api/kpis"] = [lost, json({}, 201)];
    const result = send("POST", "/api/kpis", { id: crypto.randomUUID() });
    await tick(5_000);
    expect(calls()).toEqual(["POST /api/kpis", "GET /api/auth/me"]);
    loginElsewhere();
    // Asked with the old cookie: it still names the old user
    check.give(me("a"));
    await tick(5_000);
    await expect(result).rejects.toBeInstanceOf(Unreachable);

    const next = send("PUT", ENTRY, { title: "a" });
    await tick(5_000);
    await expect(next).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toEqual([
      "POST /api/kpis",
      "GET /api/auth/me",
      "GET /api/auth/me",
    ]);
  });

  it("gets no save of the old page once /me has named the user", async () => {
    answers["GET /api/auth/me"] = [me("b")];
    await Promise.all([send("GET", "/api/auth/me"), tick()]);
    const result = send("PUT", ENTRY, { title: "a" });
    await tick();
    await expect(result).rejects.toBeInstanceOf(Unreachable);
    expect(calls()).toEqual(["GET /api/auth/me"]);

    answers["POST /api/auth/login"] = [me("b")];
    answers[`PUT ${ENTRY}`] = [json({})];
    await Promise.all([send("POST", "/api/auth/login", {}), tick()]);
    const own = send("PUT", ENTRY, { title: "b" });
    await tick();
    expect((await own).status).toBe(200);
  });

  it("does not stop the same user's saves", async () => {
    loginElsewhere();
    answers[`PUT ${ENTRY}`] = [lost, json({})];
    const result = send("PUT", ENTRY, { title: "a" });
    await tick(5_000);
    expect((await result).status).toBe(200);
  });
});

describe("a note save that replaces one with a lost answer", () => {
  it("is not refused because of the replaced one's change", async () => {
    healthy = false;
    const stale = json({ detail: "stale_note" }, 409);
    answers[`PUT ${NOTE}`] = [lost, stale, json({ id: ID, body: "two" })];
    answers[`GET ${NOTE}`] = [json({ id: ID, body: "one", updated_at: "u2" })];
    void send("PUT", NOTE, { body: "one", updated_at: "u1" });
    await tick(1_000);
    const result = send("PUT", NOTE, { body: "two", updated_at: "u1" });
    healthy = true;
    await tick(5_000);
    expect((await result).status).toBe(200);
    expect(sent.at(-1)?.body).toEqual({ body: "two", updated_at: "u2" });
  });
});

it("a request that hangs past its time is sent again", async () => {
  const hanging = vi.fn((_request: Request, init?: RequestInit) => {
    const { signal } = init ?? {};
    return new Promise<Response>((_resolve, reject) => {
      signal?.addEventListener("abort", () => {
        reject(signal.reason as Error);
      });
    });
  });
  const normal = globalThis.fetch as unknown as typeof hanging;
  let first = true;
  vi.stubGlobal("fetch", (request: Request, init?: RequestInit) => {
    if (!first) return normal(request, init);
    first = false;
    return hanging(request, init);
  });
  answers["GET /api/tags"] = [json([])];
  // The time of an attempt is the browser's own timer, which is not faked
  const result = resilientFetch(20)(new URL("/api/tags", location.href));
  await new Promise((resolve) => realTimeout(resolve, 60));
  await tick(4_000);
  expect((await result).status).toBe(200);
  expect(hanging).toHaveBeenCalledOnce();
});

describe("holds", () => {
  it.each<[string, unknown, unknown, boolean]>([
    ["a time to the minute", { t: "10:30:00" }, { t: "10:30" }, true],
    ["another time", { t: "10:31:00" }, { t: "10:30" }, false],
    ["tags in any order", { tags: ["a", "b"] }, { tags: ["B", "a"] }, true],
    ["a removed metric", { metrics: {} }, { metrics: { x: null } }, true],
    ["a kept metric", { metrics: { x: 1 } }, { metrics: { x: null } }, false],
    ["a trashed note", { deleted_at: "2026" }, { trashed: true }, true],
    ["a restored note", { deleted_at: null }, { trashed: true }, false],
    ["no record", null, { title: "a" }, false],
  ])("%s", (_, record, body, expected) => {
    expect(holds(record, body)).toBe(expected);
  });
});

describe("covers", () => {
  it("looks inside the metrics: only the given ones change", () => {
    expect(covers({ metrics: { a: 1, b: 2 } }, { metrics: { a: 3 } })).toBe(
      true,
    );
    expect(covers({ metrics: { b: 2 } }, { metrics: { a: 3 } })).toBe(false);
  });
});
