// Logout clears the user's drafts, study drafts included, after asking when there are any
// (spec 09, slice 02)
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../app";
import { client } from "../client/client.gen";
import { draftKey, legacyNoteKey, readDraft, writeDraft } from "../lib/drafts";
import { OTHER, USER } from "../test/forms";

// A page with a form that keeps a draft, as every form does
vi.mock("../features/data/DataPage", async () => {
  const { useDraft } = await import("../lib/drafts");
  return {
    DataPage: () => {
      const draft = useDraft("kpi", "new", { name: "" });
      return (
        <>
          <h1>Data page</h1>
          <label>
            Name
            <input
              onChange={(event) => {
                draft.write({ name: event.target.value });
              }}
            />
          </label>
        </>
      );
    },
  };
});

const KPI = draftKey(USER.id, "kpi", "new");
const NOTE = draftKey(USER.id, "study-note", "n1");
const THEIRS = draftKey(OTHER.id, "kpi", "new");

/** Answers me with the user and logout with `logout`; returns the paths asked for. */
function stubApi(
  logout: () => Response | Promise<Response> = () =>
    new Response(null, { status: 204 }),
) {
  const paths: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const path = new URL(request.url).pathname;
      paths.push(path);
      if (path === "/api/auth/me") {
        // After a logout the session is gone, whatever the logout answered
        return Promise.resolve(
          paths.includes("/api/auth/logout")
            ? Response.json({ detail: "not_authenticated" }, { status: 401 })
            : Response.json(USER),
        );
      }
      if (path === "/api/auth/logout") return Promise.resolve(logout());
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
  return paths;
}

async function renderPage() {
  const app = createApp(
    createMemoryHistory({ initialEntries: ["/settings/data"] }),
  );
  render(
    <QueryClientProvider client={app.queryClient}>
      <RouterProvider router={app.router} />
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { name: "Data page" });
  return app;
}

function logOut() {
  fireEvent.click(screen.getByRole("button", { name: "Log out" }));
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("scrollTo", vi.fn());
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
  localStorage.clear();
});

describe("logout", () => {
  it("asks nothing when there are no drafts", async () => {
    const paths = stubApi();
    const { router } = await renderPage();
    logOut();

    expect(screen.queryByRole("alertdialog")).toBeNull();
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/login");
    });
    expect(paths).toContain("/api/auth/logout");
  });

  it("asks first when there are drafts, and Cancel keeps them", async () => {
    const paths = stubApi();
    writeDraft(KPI, { name: "Rest" });
    await renderPage();
    logOut();

    expect(
      screen.getByRole("alertdialog", {
        name: "You have unsaved text. Log out and discard it?",
      }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(paths).not.toContain("/api/auth/logout");
    expect(readDraft(KPI)).toEqual({ name: "Rest" });
  });

  it("clears the user's drafts, study drafts included, and no one else's", async () => {
    stubApi();
    writeDraft(KPI, { name: "Rest" });
    writeDraft(NOTE, { body: "SYN" });
    writeDraft(THEIRS, { name: "Theirs" });
    localStorage.setItem(legacyNoteKey("n2"), "Old, whose?");
    const { router } = await renderPage();
    logOut();
    fireEvent.click(
      screen.getByRole("button", { name: "Log out and discard" }),
    );

    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/login");
    });
    await vi.waitFor(() => {
      expect(readDraft(KPI)).toBeNull();
    });
    expect(readDraft(NOTE)).toBeNull();
    expect(readDraft(THEIRS)).toEqual({ name: "Theirs" });
    expect(localStorage.getItem(legacyNoteKey("n2"))).toBe("Old, whose?");
  });

  it("asks about text typed a moment ago, and clears it", async () => {
    stubApi();
    const { router } = await renderPage();
    // Not in storage yet: the draft is written after a pause in typing
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Rest" },
    });
    expect(readDraft(KPI)).toBeNull();
    logOut();

    fireEvent.click(
      screen.getByRole("button", { name: "Log out and discard" }),
    );
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/login");
    });
    expect(readDraft(KPI)).toBeNull();
  });

  it("clears text typed while the logout was on its way", async () => {
    let answer: (response: Response) => void = () => undefined;
    const pending = new Promise<Response>((resolve) => {
      answer = resolve;
    });
    stubApi(() => pending);
    const { router } = await renderPage();
    logOut();
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Late" },
    });
    answer(new Response(null, { status: 204 }));

    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/login");
    });
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(readDraft(KPI)).toBeNull();
  });

  it("clears text typed while a logout was on its way that answers 401", async () => {
    let answer: (response: Response) => void = () => undefined;
    const pending = new Promise<Response>((resolve) => {
      answer = resolve;
    });
    stubApi(() => pending);
    const { router } = await renderPage();
    logOut();
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Late" },
    });
    answer(Response.json({ detail: "not_authenticated" }, { status: 401 }));

    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/login");
    });
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(readDraft(KPI)).toBeNull();
  });

  it("keeps the drafts when the logout fails", async () => {
    stubApi(() => Response.json({ detail: "unavailable" }, { status: 503 }));
    writeDraft(KPI, { name: "Rest" });
    await renderPage();
    logOut();
    fireEvent.click(
      screen.getByRole("button", { name: "Log out and discard" }),
    );

    expect(
      await screen.findByText("Could not log out. Try again."),
    ).toBeTruthy();
    expect(readDraft(KPI)).toEqual({ name: "Rest" });
  });
});
