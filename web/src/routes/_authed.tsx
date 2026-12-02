import { useMutation, useQuery } from "@tanstack/react-query";
import {
  createFileRoute,
  Link,
  Outlet,
  redirect,
  useRouter,
} from "@tanstack/react-router";

import { logoutMutation } from "../client/@tanstack/react-query.gen";
import { UndoToasts } from "../features/trackers/UndoToasts";
import { isNotAuthenticated } from "../lib/api";
import { meOptions } from "../lib/me";

export const Route = createFileRoute("/_authed")({
  beforeLoad: async ({ context, location }) => {
    try {
      const user = await context.queryClient.query({
        ...meOptions,
        // From the cache, whatever its age: the layout's own query rechecks it
        staleTime: "static",
      });
      return { user };
    } catch (error) {
      // Only then: an API that is down must not look like a logout
      if (isNotAuthenticated(error)) {
        redirect({
          to: "/login",
          search: { redirect: location.href },
          replace: true,
          throw: true,
        });
      }
      throw new Error("Cannot check the session", { cause: error });
    }
  },
  component: AuthedLayout,
  pendingComponent: Pending,
  errorComponent: LoadError,
});

function AuthedLayout() {
  const { user: checked } = Route.useRouteContext();
  // Rechecks the session while the page is open; main.tsx handles the 401
  const { data: user = checked } = useQuery(meOptions);
  const { queryClient } = Route.useRouteContext();
  const router = useRouter();

  const logout = useMutation({
    ...logoutMutation(),
    onSuccess: async () => {
      queryClient.clear();
      await router.navigate({ to: "/login" });
    },
  });
  // After a 401 main.tsx is already on the way to the login page
  const failed = logout.isError && !isNotAuthenticated(logout.error);

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-end gap-3 text-sm">
        {failed && (
          <p role="alert" className="text-danger">
            Could not log out. Try again.
          </p>
        )}
        <nav className="mr-auto flex flex-wrap gap-x-3 gap-y-1">
          <Link to="/" className="underline">
            Today
          </Link>
          <Link to="/dashboard" className="underline">
            Dashboard
          </Link>
          <Link to="/entries" className="underline">
            Entries
          </Link>
          <Link to="/trackers" className="underline">
            Trackers
          </Link>
          <Link to="/settings/metrics" className="underline">
            Metrics
          </Link>
          <Link to="/settings/kpis" className="underline">
            KPIs
          </Link>
          <Link to="/settings/data" className="underline">
            Data
          </Link>
        </nav>
        <span className="break-all text-muted">{user.email}</span>
        <button
          type="button"
          disabled={logout.isPending}
          onClick={() => {
            logout.mutate({});
          }}
          className="rounded border border-border-strong bg-surface px-3 py-1 disabled:opacity-50"
        >
          Log out
        </button>
      </div>
      <UndoToasts>
        <Outlet />
      </UndoToasts>
    </>
  );
}

function Pending() {
  return (
    <p role="status" className="text-muted">
      Loading…
    </p>
  );
}

function LoadError() {
  const router = useRouter();
  return (
    <div role="alert">
      <h1 className="text-2xl font-semibold">Something went wrong</h1>
      <p className="mt-2">The page could not be loaded. The API may be down.</p>
      <button
        type="button"
        onClick={() => {
          void router.invalidate();
        }}
        className="mt-4 rounded bg-primary px-4 py-2 text-on-primary"
      >
        Retry
      </button>
    </div>
  );
}
