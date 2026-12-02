import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../app";
import { client } from "../client/client.gen";
import { fetchWithTimeout, Unreachable } from "../lib/api";
import { meOptions } from "../lib/me";
import { reloadPage } from "../lib/reload";
import { classify, type ErrorKind, requestIdOf } from "./RouteError";

const USER = {
  id: "00000000-0000-0000-0000-000000000001",
  email: "a@example.com",
  timezone: "Europe/Madrid",
};
const REQUEST_ID = "0123456789abcdef0123456789abcdef";
const STALE = "Failed to fetch dynamically imported module: /assets/data.js";

// What the data page does on render: nothing, or throw
const page = vi.hoisted(() => ({ error: undefined as Error | undefined }));

vi.mock("../features/data/DataPage", () => ({
  DataPage: () => {
    if (page.error) throw page.error;
    return <h1>Data page</h1>;
  },
}));

vi.mock("../lib/reload", () => ({ reloadPage: vi.fn() }));

type Answer = () => Response | Error;

/** Answers `me` with what `me` currently gives, and other paths from `others`. */
function stubMe(initial: Answer, others: Record<string, Answer> = {}) {
  const me = { answer: initial };
  const fetchMock = vi.fn((request: Request) => {
    const path = new URL(request.url).pathname;
    const answer = path === "/api/auth/me" ? me.answer : others[path];
    if (!answer) return Promise.resolve(new Response(null, { status: 404 }));
    const result = answer();
    return result instanceof Error
      ? Promise.reject(result)
      : Promise.resolve(result);
  });
  vi.stubGlobal("fetch", fetchMock);
  return Object.assign(me, { fetchMock });
}

const loggedIn: Answer = () => Response.json(USER);

function renderPage(path = "/settings/data") {
  const app = createApp(createMemoryHistory({ initialEntries: [path] }));
  render(
    <QueryClientProvider client={app.queryClient}>
      <RouterProvider router={app.router} />
    </QueryClientProvider>,
  );
  return app;
}

beforeEach(() => {
  page.error = undefined;
  // The theme control in the header follows the operating system
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  // Node's Request needs an absolute URL, where the browser resolves against the page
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
  // As main.tsx sets it; it calls the stubbed fetch
  client.setConfig({ fetch: fetchWithTimeout(15_000) });
  // React reports each error a boundary catches
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("RouteError", () => {
  it("offers a retry when the API cannot be reached, and works after it", async () => {
    const me = stubMe(() => new TypeError("Failed to fetch"));
    const { router, queryClient } = renderPage();

    expect(
      await screen.findByRole("heading", { name: "Cannot reach the server" }),
    ).toBeDefined();
    expect(screen.queryByText(/Request ID/)).toBeNull();

    me.answer = loggedIn;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(
      await screen.findByRole("heading", { name: "Data page" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/settings/data");
    expect(queryClient.getQueryData(meOptions.queryKey)).toEqual(USER);
  });

  it("offers a retry and shows the request ID for a 503, without a logout", async () => {
    stubMe(() =>
      Response.json(
        { detail: "unavailable", request_id: REQUEST_ID },
        { status: 503 },
      ),
    );
    const { router } = renderPage();

    expect(
      await screen.findByRole("heading", { name: "Cannot reach the server" }),
    ).toBeDefined();
    expect(screen.getByText(REQUEST_ID)).toBeDefined();
    expect(screen.getByRole("button", { name: "Retry" })).toBeDefined();
    expect(router.state.location.pathname).toBe("/settings/data");
  });

  it("names an unexpected error with its request ID", async () => {
    stubMe(() =>
      Response.json(
        { detail: "internal_error", request_id: REQUEST_ID },
        { status: 500 },
      ),
    );
    const { router } = renderPage();

    expect(
      await screen.findByRole("heading", { name: "Something went wrong" }),
    ).toBeDefined();
    expect(screen.getByText(REQUEST_ID)).toBeDefined();
    expect(router.state.location.pathname).toBe("/settings/data");
  });

  it("offers a reload when a script of the page is gone, inside the navigation", async () => {
    stubMe(loggedIn);
    page.error = new TypeError(STALE);
    const { queryClient } = renderPage();

    expect(
      await screen.findByRole("heading", {
        name: "A new version of the app is available",
      }),
    ).toBeDefined();
    // The layout around the page stays, with its navigation and logout
    expect(screen.getByRole("link", { name: "Entries" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Log out" })).toBeDefined();
    expect(queryClient.getQueryData(meOptions.queryKey)).toEqual(USER);

    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(reloadPage).toHaveBeenCalledOnce();
  });

  it("keeps the navigation when a page throws an unexpected error", async () => {
    stubMe(loggedIn);
    page.error = new TypeError("Cannot read properties of undefined");
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Something went wrong" }),
    ).toBeDefined();
    expect(screen.getByRole("link", { name: "Today" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Log out" })).toBeDefined();
  });
});

describe("queries while the server is unavailable", () => {
  it("show the page's error after one request, without retries", async () => {
    const unavailable = () =>
      Response.json(
        { detail: "unavailable", request_id: REQUEST_ID },
        { status: 503 },
      );
    const { fetchMock } = stubMe(loggedIn, {
      "/api/entries": unavailable,
      "/api/tags": unavailable,
    });
    renderPage("/entries");

    // Before the first retry would start, 1 s after the failure
    expect(
      await screen.findByText("The entries could not be loaded."),
    ).toBeDefined();
    const entryCalls = fetchMock.mock.calls.filter(
      ([request]) => new URL(request.url).pathname === "/api/entries",
    );
    expect(entryCalls).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Log out" })).toBeDefined();
  });
});

describe("classify", () => {
  const wrapped = (cause: unknown) => new Error("Cannot check", { cause });

  // Typed: inferred, the rows would be one union that each error is checked against
  const cases: [string, unknown, ErrorKind][] = [
    [
      "no answer",
      new Unreachable(new TypeError("Failed to fetch")),
      "unavailable",
    ],
    ["no answer, wrapped", wrapped(new Unreachable(null)), "unavailable"],
    ["a 503", { detail: "unavailable", request_id: REQUEST_ID }, "unavailable"],
    ["nginx's 502", { detail: "unavailable" }, "unavailable"],
    ["a proxy's HTML page", "<html>Bad Gateway</html>", "unavailable"],
    ["a gone script", new TypeError(STALE), "stale"],
    ["a gone script, wrapped", wrapped(new TypeError(STALE)), "stale"],
    [
      "a 500",
      { detail: "internal_error", request_id: REQUEST_ID },
      "unexpected",
    ],
    ["a bug of the page", new TypeError("x is undefined"), "unexpected"],
    ["a 404", { detail: "not_found" }, "unexpected"],
  ];

  it.each(cases)("%s", (_, error, kind) => {
    expect(classify(error)).toBe(kind);
  });

  it("finds the request ID through causes", () => {
    expect(requestIdOf(wrapped({ request_id: REQUEST_ID }))).toBe(REQUEST_ID);
    expect(requestIdOf(new Error("no ID"))).toBeUndefined();
  });
});
