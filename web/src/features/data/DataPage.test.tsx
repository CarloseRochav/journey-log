import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../../app";
import { client } from "../../client/client.gen";
import { filenameFrom } from "../../lib/download";

const USER = {
  id: "00000000-0000-0000-0000-000000000001",
  email: "a@example.com",
  timezone: "Europe/Madrid",
};

type Answer = Response | Error;

/** Answers `me` with the user until `loggedOut`, and the exports with `answer`. */
function stubApi(answer: () => Answer) {
  const state = { loggedOut: false };
  const fetchMock = vi.fn((request: Request) => {
    const path = new URL(request.url).pathname;
    if (path === "/api/auth/me") {
      return Promise.resolve(
        state.loggedOut ? notAuthenticated() : Response.json(USER),
      );
    }
    if (path.startsWith("/api/export/")) {
      const result = answer();
      return result instanceof Error
        ? Promise.reject(result)
        : Promise.resolve(result);
    }
    return Promise.resolve(new Response(null, { status: 404 }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return { state, fetchMock };
}

function notAuthenticated() {
  return Response.json({ detail: "not_authenticated" }, { status: 401 });
}

function file(name: string, type: string) {
  return new Response("content", {
    headers: {
      "Content-Type": type,
      "Content-Disposition": `attachment; filename="${name}"`,
    },
  });
}

function renderPage() {
  const { queryClient, router } = createApp(
    createMemoryHistory({ initialEntries: ["/settings/data"] }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** What the page handed the browser to save. */
function spySaves() {
  const created = vi.fn(() => "blob:export");
  // jsdom has no object URLs
  vi.stubGlobal(
    "URL",
    class extends URL {
      static override createObjectURL = created;
      static override revokeObjectURL = vi.fn();
    },
  );
  const names: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    names.push(this.download);
  });
  return { createObjectURL: created, names };
}

beforeEach(() => {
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
  // The client's default is the fetch of before the stub
  client.setConfig({ fetch: (request) => fetch(request) });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("DataPage", () => {
  it.each([
    ["Download JSON", "journey-log-2026-12-01.json", "application/json"],
    ["Download CSV (zip)", "journey-log-2026-12-01.zip", "application/zip"],
    [
      "Download notes (Markdown zip)",
      "journey-log-notes-2026-12-01.zip",
      "application/zip",
    ],
  ])("%s saves the file with the API's name", async (label, name, type) => {
    stubApi(() => file(name, type));
    const saves = spySaves();
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: label }));

    await waitFor(() => {
      expect(saves.names).toEqual([name]);
    });
    expect(saves.createObjectURL).toHaveBeenCalledOnce();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([
    [
      "an error of the API",
      () => Response.json({ detail: "internal_error" }, { status: 500 }),
    ],
    ["a network error", () => new TypeError("Failed to fetch")],
  ])("shows a message and saves nothing after %s", async (_, answer) => {
    stubApi(answer);
    const saves = spySaves();
    renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Download JSON" }),
    );

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "The export failed. Try again.",
    );
    expect(saves.createObjectURL).not.toHaveBeenCalled();
    expect(saves.names).toEqual([]);
  });

  it("goes to the login page after a 401", async () => {
    const { state } = stubApi(() => {
      state.loggedOut = true;
      return notAuthenticated();
    });
    const saves = spySaves();
    const router = renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Download CSV (zip)" }),
    );

    expect(
      await screen.findByRole("heading", { name: "Log in" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/login");
    expect(screen.queryByText("The export failed. Try again.")).toBeNull();
    expect(saves.names).toEqual([]);
  });
});

describe("filenameFrom", () => {
  function withHeader(value?: string) {
    return new Response(null, {
      headers: value ? { "Content-Disposition": value } : {},
    });
  }

  it("takes the quoted name", () => {
    expect(
      filenameFrom(
        withHeader('attachment; filename="journey-log-2026-12-01.zip"'),
        "x",
      ),
    ).toBe("journey-log-2026-12-01.zip");
  });

  it("falls back without the header", () => {
    expect(filenameFrom(withHeader(), "journey-log.json")).toBe(
      "journey-log.json",
    );
  });

  it("falls back without a file name", () => {
    expect(filenameFrom(withHeader("attachment"), "journey-log.zip")).toBe(
      "journey-log.zip",
    );
  });
});
