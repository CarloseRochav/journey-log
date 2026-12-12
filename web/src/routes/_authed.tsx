import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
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
import { clearUserDrafts, flushDrafts, hasDrafts } from "../lib/drafts";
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
});

function AuthedLayout() {
  const { user: checked } = Route.useRouteContext();
  // Rechecks the session while the page is open; main.tsx handles the 401
  const { data: user = checked } = useQuery(meOptions);
  const { queryClient } = Route.useRouteContext();
  const router = useRouter();
  const [asking, setAsking] = useState(false);

  const logout = useMutation({
    ...logoutMutation(),
    // Taken when the user asked: the cache, and the id with it, is cleared below
    onMutate: () => ({ userId: user.id }),
    onSuccess: async (_data, _variables, { userId }) => {
      // Text typed while the logout was on its way too
      flushDrafts();
      clearUserDrafts(userId);
      queryClient.clear();
      await router.navigate({ to: "/login" });
      // Again: a form that unmounted late may have written its last keystrokes (spec 09)
      clearUserDrafts(userId);
    },
    onError: (error, _variables, context) => {
      // The session had already ended: the user still asked to log out
      if (context && isNotAuthenticated(error)) {
        flushDrafts();
        clearUserDrafts(context.userId);
      }
    },
  });
  // After a 401 main.tsx is already on the way to the login page
  const failed = logout.isError && !isNotAuthenticated(logout.error);

  function logOut() {
    setAsking(false);
    logout.mutate({});
  }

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
          <Link to="/study" className="underline">
            Study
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
            // Text typed in the last moment is not in storage yet
            flushDrafts();
            if (hasDrafts(user.id)) setAsking(true);
            else logOut();
          }}
          className="rounded border border-border-strong bg-surface px-3 py-1 disabled:opacity-50"
        >
          Log out
        </button>
      </div>
      {asking && (
        <div
          role="alertdialog"
          aria-labelledby="logout-drafts"
          className="mb-6 rounded border border-danger p-3"
        >
          <p id="logout-drafts">
            You have unsaved text. Log out and discard it?
          </p>
          <div className="mt-2 flex gap-2 text-sm">
            <button
              type="button"
              onClick={logOut}
              className="rounded border border-border-strong bg-surface px-3 py-1"
            >
              Log out and discard
            </button>
            <button
              type="button"
              onClick={() => {
                setAsking(false);
              }}
              className="rounded border border-border-strong bg-surface px-3 py-1"
            >
              Cancel
            </button>
          </div>
        </div>
      )}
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
