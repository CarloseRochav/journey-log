import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../../app";
import { client } from "../../client/client.gen";
import type { SearchHit } from "../../client/types.gen";

const USER = {
  id: "00000000-0000-0000-0000-000000000001",
  email: "a@example.com",
  timezone: "Europe/Madrid",
};

const NOTE = "00000000-0000-0000-0000-0000000000a1";
const UNTITLED = "00000000-0000-0000-0000-0000000000a2";
const TCP = "00000000-0000-0000-0000-00000000000c";

const HITS: SearchHit[] = [
  {
    id: NOTE,
    topic_id: TCP,
    topic_path: ["Networking", "Transport layer", "TCP handshake"],
    note_date: "2026-03-02",
    title: "Flags",
    snippet: "Using <b>bold</b> for the \u0002SYN\u0003 flag",
    rank: 0.5,
  },
  {
    id: UNTITLED,
    topic_id: TCP,
    topic_path: ["Networking"],
    note_date: "2026-03-01",
    title: null,
    snippet: "the \u0002SYN\u0003 again",
    rank: 0.1,
  },
];

/** Answers the search with hits; returns the search URLs asked for. */
function stubApi(hits: SearchHit[]): URL[] {
  const asked: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/auth/me") {
        return Promise.resolve(Response.json(USER));
      }
      if (url.pathname === "/api/study/topics") {
        return Promise.resolve(Response.json([]));
      }
      if (url.pathname === "/api/study/search") {
        asked.push(url);
        return Promise.resolve(Response.json(hits));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
  return asked;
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

describe("SearchPage", () => {
  it("shows each note with its path and a highlighted snippet", async () => {
    const asked = stubApi(HITS);
    renderAt("/study/search?q=syn");

    const link = await screen.findByRole("link", { name: "Flags" });
    expect(link.getAttribute("href")).toBe(`/study/notes/${NOTE}`);
    const item = link.closest("li");
    if (item === null) throw new Error("no list item");
    expect(
      within(item).getByText(
        "2026-03-02 · Networking › Transport layer › TCP handshake",
      ),
    ).toBeTruthy();
    const marks = item.querySelectorAll("mark");
    expect([...marks].map((mark) => mark.textContent)).toEqual(["SYN"]);
    // Markup in a note is text: no element is made from it
    expect(item.querySelector("b")).toBeNull();
    expect(item.textContent).toContain("Using <b>bold</b> for the SYN flag");

    expect(
      screen.getByRole("link", { name: "Untitled note" }).getAttribute("href"),
    ).toBe(`/study/notes/${UNTITLED}`);
    expect(asked.map((url) => url.searchParams.get("q"))).toEqual(["syn"]);
  });

  it("says when nothing matches", async () => {
    stubApi([]);
    renderAt("/study/search?q=nothing");
    expect(await screen.findByText("No notes match.")).toBeTruthy();
  });

  it("does not search for a blank query", async () => {
    const asked = stubApi(HITS);
    renderAt("/study/search?q=%20%20");
    expect(
      await screen.findByText("Type words to look for in your notes."),
    ).toBeTruthy();
    expect(asked).toEqual([]);
  });

  it("searches from the box in the sidebar", async () => {
    const asked = stubApi(HITS);
    const router = renderAt("/study");

    const box = await screen.findByRole("searchbox", { name: "Search notes" });
    fireEvent.change(box, { target: { value: "  syn  " } });
    fireEvent.submit(box);

    await screen.findByRole("link", { name: "Flags" });
    expect(router.state.location.pathname).toBe("/study/search");
    expect(router.state.location.search).toEqual({ q: "syn" });
    expect(asked.at(-1)?.searchParams.get("q")).toBe("syn");
    // The box keeps what was searched
    expect(
      screen.getByRole("searchbox", { name: "Search notes" }),
    ).toHaveProperty("value", "syn");
  });
});
