import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import {
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../../app";
import { client } from "../../client/client.gen";
import type { TopicNode } from "../../client/types.gen";

const USER = {
  id: "00000000-0000-0000-0000-000000000001",
  email: "a@example.com",
  timezone: "Europe/Madrid",
};

const NET = "00000000-0000-0000-0000-00000000000a";
const TRANSPORT = "00000000-0000-0000-0000-00000000000b";
const TCP = "00000000-0000-0000-0000-00000000000c";
const ALGORITHMS = "00000000-0000-0000-0000-00000000000d";

function node(
  id: string,
  parent_id: string | null,
  path: string[],
  fields: Partial<TopicNode> = {},
): TopicNode {
  return {
    id,
    parent_id,
    title: path.at(-1) ?? "",
    status: "active",
    position: 0,
    depth: path.length,
    path,
    archived: false,
    note_count: 0,
    total_note_count: 0,
    ...fields,
  };
}

const ROWS: TopicNode[] = [
  node(NET, null, ["Networking"]),
  node(TRANSPORT, NET, ["Networking", "Transport layer"]),
  node(TCP, TRANSPORT, ["Networking", "Transport layer", "TCP handshake"], {
    status: "paused",
  }),
  node(ALGORITHMS, null, ["Algorithms"], { position: 1 }),
];

function stubApi(rows: TopicNode[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/auth/me") return Promise.resolve(Response.json(USER));
      if (path === "/api/study/topics") {
        return Promise.resolve(Response.json(rows));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
}

/** The topics, and an empty page of notes; returns the URLs of the note lists asked for. */
function stubApiWithNotes(rows: TopicNode[]): URL[] {
  const asked: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/auth/me") {
        return Promise.resolve(Response.json(USER));
      }
      if (url.pathname === "/api/study/topics") {
        return Promise.resolve(Response.json(rows));
      }
      if (url.pathname === "/api/study/notes") {
        asked.push(url);
        return Promise.resolve(Response.json({ notes: [], next_cursor: null }));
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

describe("TopicPage", () => {
  it("opens a deep topic with its breadcrumb path", async () => {
    stubApi(ROWS);
    renderAt(`/study/${TCP}`);

    const crumbs = await screen.findByRole("navigation", {
      name: "Breadcrumb",
    });
    const links = within(crumbs).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "Networking",
      "Transport layer",
    ]);
    expect(links[0]?.getAttribute("href")).toBe(`/study/${NET}`);
    expect(within(crumbs).getByText("TCP handshake")).toHaveProperty(
      "ariaCurrent",
      "page",
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain(
      "Paused",
    );
  });

  it("includes subtopics by default, and keeps the choice in the URL", async () => {
    const asked = stubApiWithNotes(ROWS);
    const router = renderAt(`/study/${NET}`);

    const toggle = await screen.findByRole("checkbox", {
      name: "Include subtopics",
    });
    expect(toggle).toHaveProperty("checked", true);
    await waitFor(() => {
      expect(asked.at(-1)?.searchParams.get("include_subtopics")).toBe("true");
    });
    expect(asked.at(-1)?.searchParams.get("topic_id")).toBe(NET);

    fireEvent.click(toggle);

    await waitFor(() => {
      expect(asked.at(-1)?.searchParams.get("include_subtopics")).toBe("false");
    });
    expect(router.state.location.search).toEqual({ subtopics: false });
    expect(
      screen.getByRole("checkbox", { name: "Include subtopics" }),
    ).toHaveProperty("checked", false);
  });

  it("opens with subtopics off from the URL", async () => {
    const asked = stubApiWithNotes(ROWS);
    renderAt(`/study/${NET}?subtopics=false`);

    expect(
      await screen.findByRole("checkbox", { name: "Include subtopics" }),
    ).toHaveProperty("checked", false);
    await waitFor(() => {
      expect(asked.at(-1)?.searchParams.get("include_subtopics")).toBe("false");
    });
  });

  it("answers an unknown topic with the not-found page", async () => {
    stubApi(ROWS);
    renderAt("/study/00000000-0000-0000-0000-0000000000ff");

    expect(
      await screen.findByRole("heading", { name: "Page not found" }),
    ).toBeTruthy();
  });

  it("offers no move into the topic's own subtree", async () => {
    stubApi(ROWS);
    renderAt(`/study/${NET}`);

    fireEvent.click(await screen.findByRole("button", { name: "Move to…" }));

    const picker = screen.getByRole("combobox", { name: "Move to" });
    const options = within(picker)
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toEqual(["Algorithms"]);
  });

  it("shows the tree in the sidebar, collapsible", async () => {
    stubApi(ROWS);
    renderAt("/study");

    const tree = await screen.findByRole("navigation", { name: "Topics" });
    // The sidebar is there before the topics
    expect(
      await within(tree).findByRole("link", { name: "TCP handshake" }),
    ).toBeTruthy();

    fireEvent.click(
      within(tree).getByRole("button", { name: "Collapse Networking" }),
    );

    expect(
      within(tree).queryByRole("link", { name: "TCP handshake" }),
    ).toBeNull();
    expect(
      within(tree).getByRole("button", { name: "Expand Networking" }),
    ).toHaveProperty("ariaExpanded", "false");
  });
});
