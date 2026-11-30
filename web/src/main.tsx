import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
  hashKey,
} from "@tanstack/react-query";
import { createRouter, RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { client } from "./client/client.gen";
import { fetchWithTimeout, isNotAuthenticated } from "./lib/api";
import { meOptions } from "./lib/me";
import { onLoginElsewhere } from "./lib/session";
import { routeTree } from "./routeTree.gen";
import "./styles.css";

// Long enough for a cold start of the API
client.setConfig({ fetch: fetchWithTimeout(15_000) });

const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: handleError }),
  mutationCache: new MutationCache({ onError: handleError }),
  defaultOptions: {
    queries: {
      // By default an offline browser pauses the query, which would look like loading
      networkMode: "always",
      retry: (failures, error) => !isNotAuthenticated(error) && failures < 3,
    },
    mutations: { networkMode: "always" },
  },
});

const router = createRouter({ routeTree, context: { queryClient } });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

/** Ends the session in the browser when the API says that it has ended. */
function handleError(error: unknown) {
  if (!isNotAuthenticated(error)) return;
  // Without a user the layout's check is running, and redirects. Invalidating would start
  // that check again, without end.
  if (!queryClient.getQueryData(meOptions.queryKey)) return;
  queryClient.clear();
  // Runs the layout's check again
  void router.invalidate();
}

// Another tab can log in as someone else: the session is then valid, so nothing else clears
// what this page holds of the user before. Logging in removes the query first, which forgets
// the user, so that is no change.
const meHash = hashKey(meOptions.queryKey);
let email: string | undefined;
queryClient.getQueryCache().subscribe(({ query }) => {
  if (query.queryHash !== meHash) return;
  const next = queryClient.getQueryData(meOptions.queryKey)?.email;
  const changed = email !== undefined && next !== undefined && next !== email;
  email = next;
  if (changed) window.location.reload();
});

// Rechecks the user at once, and also where no layout does, such as on the status page
onLoginElsewhere(() => {
  void queryClient.refetchQueries({
    queryKey: meOptions.queryKey,
    type: "all",
  });
});

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");

// The browser can bring back a whole page on "back", without running the layout's check:
// it would show a protected page after logout. Hidden first, so it does not flash.
window.addEventListener("pagehide", () => {
  root.hidden = true;
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) window.location.reload();
});

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
