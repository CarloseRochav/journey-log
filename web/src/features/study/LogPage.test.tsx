import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../../app";
import { client } from "../../client/client.gen";
import type { StudyDay, StudyStreak, StudyWeek } from "../../client/types.gen";

const USER = {
  id: "00000000-0000-0000-0000-000000000001",
  email: "a@example.com",
  timezone: "Europe/Madrid",
};

const WEEKS: StudyWeek[] = [
  { week_start: "2026-11-23", notes: 2, minutes: 90 },
  { week_start: "2026-11-30", notes: 0, minutes: 0 },
  { week_start: "2026-12-07", notes: 1, minutes: 25 },
];
const DAYS: StudyDay[] = [
  { day: "2026-12-08", notes: 1, minutes: 25 },
  { day: "2026-11-24", notes: 2, minutes: 90 },
];
const STREAK: StudyStreak = {
  current_days: 1,
  longest_days: 3,
  last_day: "2026-12-08",
};

interface Stub {
  asked: URL[];
  failLog: { value: boolean };
}

function stubApi(failLog = false): Stub {
  const stub: Stub = { asked: [], failLog: { value: failLog } };
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const url = new URL(request.url);
      stub.asked.push(url);
      switch (url.pathname) {
        case "/api/auth/me":
          return Promise.resolve(Response.json(USER));
        case "/api/study/topics":
          return Promise.resolve(Response.json([]));
        case "/api/study/weeks":
          return Promise.resolve(Response.json(WEEKS));
        case "/api/study/log":
          return Promise.resolve(
            stub.failLog.value
              ? // Not retried, so the error shows at once
                Response.json(
                  { detail: "unavailable", request_id: "x" },
                  { status: 503 },
                )
              : Response.json(DAYS),
          );
        case "/api/study/streak":
          return Promise.resolve(Response.json(STREAK));
        default:
          return Promise.resolve(new Response(null, { status: 404 }));
      }
    }),
  );
  return stub;
}

function renderAt(url: string) {
  const { queryClient, router } = createApp(
    createMemoryHistory({ initialEntries: [url] }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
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
  client.setConfig({ fetch: (request) => fetch(request) });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("LogPage", () => {
  it("shows the streak, every week with an empty one as zero, and the days", async () => {
    stubApi();
    renderAt("/study/log");

    expect(await screen.findByText("1 day")).toBeTruthy();
    expect(screen.getByText(/Longest: 3 days/)).toBeTruthy();

    const table = await screen.findByRole("table");
    const rows = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
    expect(rows).toEqual([
      expect.stringContaining("1 h 30 min"),
      expect.stringContaining("0 min0"),
      expect.stringContaining("25 min1"),
    ]);

    const days = screen.getByRole("region", { name: "Notes by date" });
    const items = within(days)
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(items).toEqual([
      expect.stringContaining("1 note · 25 min"),
      expect.stringContaining("2 notes · 1 h 30 min"),
    ]);
  });

  it("asks for the weeks chosen in the URL, up to today", async () => {
    const { asked } = stubApi();
    renderAt("/study/log?weeks=4");

    await screen.findByRole("table");
    const weeks = asked.find((url) => url.pathname === "/api/study/weeks");
    if (weeks === undefined) throw new Error("weeks not asked");
    const from = weeks.searchParams.get("from") ?? "";
    const to = weeks.searchParams.get("to") ?? "";
    // A Monday, 3 weeks before this week's
    expect(new Date(`${from}T00:00:00Z`).getUTCDay()).toBe(1);
    const span = (Date.parse(to) - Date.parse(from)) / 86_400_000;
    expect(span).toBeGreaterThanOrEqual(21);
    expect(span).toBeLessThan(28);
  });

  it("offers a retry when the log cannot be loaded", async () => {
    const stub = stubApi(true);
    renderAt("/study/log");

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The study log could not be loaded.");
    stub.failLog.value = false;
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/2 notes · 1 h 30 min/)).toBeTruthy();
  });
});
