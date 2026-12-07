import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import {
  cleanup,
  fireEvent,
  render,
  screen,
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
const UDP = "00000000-0000-0000-0000-00000000000d";
const OLD = "00000000-0000-0000-0000-00000000000e";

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
  node(TCP, TRANSPORT, ["Networking", "Transport layer", "TCP handshake"]),
  node(UDP, TRANSPORT, ["Networking", "Transport layer", "UDP"], {
    position: 1,
    note_count: 2,
    total_note_count: 2,
  }),
  node(OLD, TCP, ["Networking", "Transport layer", "TCP handshake", "Old"], {
    archived: true,
  }),
];

interface Deleted {
  paths: string[];
}

/** The tree, empty note lists, and a DELETE answered with the given status. */
function stubApi(deleteStatus: number, body?: unknown): Deleted {
  const deleted: Deleted = { paths: [] };
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/auth/me") {
        return Promise.resolve(Response.json(USER));
      }
      if (request.method === "DELETE") {
        deleted.paths.push(url.pathname);
        return Promise.resolve(
          body === undefined
            ? new Response(null, { status: deleteStatus })
            : Response.json(body, { status: deleteStatus }),
        );
      }
      if (url.pathname === "/api/study/topics") {
        return Promise.resolve(Response.json(ROWS));
      }
      if (url.pathname === "/api/study/notes") {
        return Promise.resolve(Response.json({ notes: [], next_cursor: null }));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
  return deleted;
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

async function heading(title: string) {
  await screen.findByRole("heading", { level: 1, name: new RegExp(title) });
}

describe("Delete a topic", () => {
  it("is offered for a topic without subtopics or notes", async () => {
    stubApi(204);
    renderAt(`/study/${OLD}`);
    await heading("Old");
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
  });

  it("is not offered with a subtopic, an archived one too, or with notes", async () => {
    stubApi(204);
    for (const [id, title] of [
      [TRANSPORT, "Transport layer"],
      [TCP, "TCP handshake"],
      [UDP, "UDP"],
    ] as const) {
      cleanup();
      renderAt(`/study/${id}`);
      await heading(title);
      expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    }
  });

  it("deletes nothing when cancelled", async () => {
    const deleted = stubApi(204);
    renderAt(`/study/${OLD}`);
    await heading("Old");

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
    expect(deleted.paths).toEqual([]);
  });

  it("deletes after the confirmation and opens the parent", async () => {
    const deleted = stubApi(204);
    const router = renderAt(`/study/${OLD}`);
    await heading("Old");

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete" }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe(`/study/${TCP}`);
    });
    expect(deleted.paths).toEqual([`/api/study/topics/${OLD}`]);
  });

  it("says why a topic that is not empty stays", async () => {
    stubApi(409, { detail: "topic_not_empty" });
    renderAt(`/study/${OLD}`);
    await heading("Old");

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete" }));

    expect((await screen.findByRole("alert")).textContent).toMatch(
      /Only an empty topic can be deleted/,
    );
  });
});
