import type { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  Link,
  Outlet,
} from "@tanstack/react-router";

import { NotFound } from "../components/NotFound";
import { ThemeControl } from "../components/ThemeControl";
import { WakingUp } from "../components/WakingUp";

interface RouterContext {
  queryClient: QueryClient;
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFound,
});

function RootLayout() {
  return (
    <div className="min-h-screen bg-page text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <Link to="/" className="font-semibold">
            Journey Log
          </Link>
          <div className="flex items-center gap-4">
            <ThemeControl />
            <Link to="/status" className="text-sm text-muted underline">
              Status
            </Link>
          </div>
        </div>
      </header>
      <WakingUp />
      <main className="mx-auto max-w-3xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}
