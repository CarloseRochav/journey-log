import { QueryClientProvider, hashKey } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { createApp } from "./app";
import { client } from "./client/client.gen";
import { meOptions } from "./lib/me";
import {
  loginElsewhere,
  onUserChanged,
  resilientFetch,
} from "./lib/resilientFetch";
import { onLoginElsewhere } from "./lib/session";
import "./styles.css";

// 15 s per attempt; without an answer it waits for the server and tries again (spec 09)
client.setConfig({ fetch: resilientFetch(15_000) });

// What this page shows is the last user's. Their drafts stay, under their own keys
onUserChanged(() => {
  window.location.reload();
});

const { queryClient, router } = createApp();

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
  // The cookie may be another user's now, before this page knows it
  loginElsewhere();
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
