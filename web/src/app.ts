import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { createRouter, type RouterHistory } from "@tanstack/react-router";

import { RouteError } from "./components/RouteError";
import { isNotAuthenticated } from "./lib/api";
import { meOptions } from "./lib/me";
import { routeTree } from "./routeTree.gen";

/** The query client and the router, without the page's DOM: tests build their own. */
export function createApp(history?: RouterHistory) {
  const queryClient: QueryClient = new QueryClient({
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

  const router = createRouter({
    routeTree,
    context: { queryClient },
    history,
    // Inside the layouts: navigation and logout stay usable
    defaultErrorComponent: RouteError,
  });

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

  return { queryClient, router };
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createApp>["router"];
  }
}
