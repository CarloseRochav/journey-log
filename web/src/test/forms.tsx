// Renders one form as the app does, below an "/_authed" route whose check returned the user,
// with the API stubbed. For the draft tests of every form (spec 09).
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";

import { client } from "../client/client.gen";
import type { UserOut } from "../client/types.gen";
import { UndoToasts } from "../features/trackers/UndoToasts";
import { meOptions } from "../lib/me";

export const USER: UserOut = {
  id: "00000000-0000-0000-0000-0000000000e1",
  email: "a@example.com",
  timezone: "Etc/UTC",
};

export const OTHER: UserOut = {
  id: "00000000-0000-0000-0000-0000000000e2",
  email: "b@example.com",
  timezone: "Etc/UTC",
};

export interface Sent {
  method: string;
  path: string;
  body: unknown;
}

/** Answers "METHOD /path" with the next of its answers, else 500; returns what was sent. */
export function stubApi(answers: Record<string, (() => Response)[]>): Sent[] {
  const sent: Sent[] = [];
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
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const text = await request.text();
      const path = new URL(request.url).pathname;
      sent.push({
        method: request.method,
        path,
        body: text ? (JSON.parse(text) as unknown) : null,
      });
      const queue = answers[`${request.method} ${path}`];
      // The last answer repeats: lists are fetched again after a save
      const answer = queue && queue.length > 1 ? queue.shift() : queue?.[0];
      return answer ? answer() : new Response(null, { status: 500 });
    }),
  );
  return sent;
}

export function json(body: unknown, status = 200): () => Response {
  return () => Response.json(body, { status });
}

export function failure(): () => Response {
  return () => Response.json({ detail: "unavailable" }, { status: 503 });
}

/** One QueryClient per "page load": a reload starts with an empty cache. */
export function renderForm(form: () => ReactNode, user: UserOut = USER) {
  // The router restores the scroll, which jsdom does not have
  vi.stubGlobal("scrollTo", vi.fn());
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  // What the layout's check leaves in the cache
  queryClient.setQueryData(meOptions.queryKey, user);
  const root = createRootRoute();
  const authed = createRoute({
    getParentRoute: () => root,
    id: "_authed",
    beforeLoad: () => ({ user }),
  });
  const page = createRoute({
    getParentRoute: () => authed,
    path: "/",
    component: () => <UndoToasts>{form()}</UndoToasts>,
  });
  const router = createRouter({
    routeTree: root.addChildren([authed.addChildren([page])]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

export function blockStorage() {
  const blocked = () => {
    throw new DOMException("blocked", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "key").mockImplementation(blocked);
}
