import { useMutation, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, useRouter } from "@tanstack/react-router";
import type { SubmitEvent } from "react";

import { loginMutation } from "../client/@tanstack/react-query.gen";
import type { LoginError } from "../client/types.gen";
import { meOptions } from "../lib/me";
import { safeRedirect } from "../lib/redirect";
import { announceLogin } from "../lib/session";

interface LoginSearch {
  redirect?: string;
}

export const Route = createFileRoute("/login")({
  validateSearch: (search): LoginSearch =>
    typeof search.redirect === "string" ? { redirect: search.redirect } : {},
  component: Login,
});

function Login() {
  const { redirect } = Route.useSearch();
  const queryClient = useQueryClient();
  const router = useRouter();

  const login = useMutation({
    ...loginMutation(),
    onSuccess: (user) => {
      // Another user may have been logged in
      queryClient.clear();
      queryClient.setQueryData(meOptions.queryKey, user);
      announceLogin();
      router.history.replace(safeRedirect(redirect, window.location.origin));
    },
  });

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    login.mutate({
      body: { email: field(form, "email"), password: field(form, "password") },
    });
  }

  return (
    <form onSubmit={submit} className="mx-auto flex max-w-sm flex-col gap-4">
      <h1 className="text-2xl font-semibold">Log in</h1>
      {/* No maxLength: it would silently cut a pasted password */}
      <label className="flex flex-col gap-1">
        Email
        <input
          name="email"
          type="email"
          autoComplete="username"
          required
          className="rounded border border-border-strong bg-surface px-3 py-2"
        />
      </label>
      <label className="flex flex-col gap-1">
        Password
        <input
          name="password"
          type="password"
          autoComplete="current-password"
          required
          className="rounded border border-border-strong bg-surface px-3 py-2"
        />
      </label>
      {login.isError && (
        <p role="alert" className="text-danger">
          {message(login.error)}
        </p>
      )}
      <button
        type="submit"
        disabled={login.isPending}
        className="rounded bg-primary px-4 py-2 text-on-primary disabled:opacity-50"
      >
        {login.isPending ? "Logging in…" : "Log in"}
      </button>
    </form>
  );
}

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

// The error is whatever arrived; only the API's own 401 and 422 have a detail like these
function message({ detail }: Partial<LoginError>): string {
  // The 422 is for input that no user can have. The 401 does not say whether the email is locked
  return detail === "invalid_credentials" || Array.isArray(detail)
    ? "Wrong email or password. After 5 failed attempts, login is locked for 15 minutes."
    : "Could not log in. Try again.";
}
