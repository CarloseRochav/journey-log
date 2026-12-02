import { type ErrorComponentProps, useRouter } from "@tanstack/react-router";

import { Unreachable } from "../lib/api";
import { reloadPage } from "../lib/reload";

export type ErrorKind = "unavailable" | "stale" | "unexpected";

// What browsers say when a script of the page cannot be loaded: Chrome, Firefox, Safari
const STALE_SCRIPT = [
  "Failed to fetch dynamically imported module",
  "error loading dynamically imported module",
  "Importing a module script failed",
];

// A route's own error can wrap the one that caused it, as the session check does
const MAX_CAUSES = 5;

/** The error and its causes, outermost first. */
function chain(error: unknown): unknown[] {
  const errors = [error];
  let current = error;
  while (current instanceof Error && errors.length <= MAX_CAUSES) {
    current = current.cause;
    if (current === undefined) break;
    errors.push(current);
  }
  return errors;
}

function detailOf(error: unknown): unknown {
  return typeof error === "object" && error !== null && "detail" in error
    ? error.detail
    : undefined;
}

function isUnavailable(error: unknown): boolean {
  if (error instanceof Unreachable) return true;
  // The client throws a body that is not JSON as text: a proxy's own page
  if (typeof error === "string") return true;
  return detailOf(error) === "unavailable";
}

function isStaleScript(error: unknown): boolean {
  return (
    error instanceof Error &&
    STALE_SCRIPT.some((message) => error.message.includes(message))
  );
}

export function classify(error: unknown): ErrorKind {
  const errors = chain(error);
  if (errors.some(isStaleScript)) return "stale";
  if (errors.some(isUnavailable)) return "unavailable";
  return "unexpected";
}

/** The ID of the API's log line for this error, when the API answered with one. */
export function requestIdOf(error: unknown): string | undefined {
  for (const candidate of chain(error)) {
    if (
      typeof candidate === "object" &&
      candidate !== null &&
      "request_id" in candidate &&
      typeof candidate.request_id === "string"
    ) {
      return candidate.request_id;
    }
  }
  return undefined;
}

const TEXT: Record<ErrorKind, { title: string; message: string }> = {
  unavailable: {
    title: "Cannot reach the server",
    message:
      "The server is not answering right now. Your data is safe; try again.",
  },
  stale: {
    title: "A new version of the app is available",
    message:
      "This page belongs to an older version. Reload to get the new one.",
  },
  unexpected: {
    title: "Something went wrong",
    message: "The page could not be shown.",
  },
};

/**
 * The router's error component: in place of the route that failed, so the layouts around
 * it, with their navigation and logout, stay. It never ends the session: only a 401 does.
 */
export function RouteError({ error }: ErrorComponentProps) {
  const router = useRouter();
  const kind = classify(error);
  const requestId = requestIdOf(error);
  const { title, message } = TEXT[kind];

  return (
    <div role="alert">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <p className="mt-2">{message}</p>
      {requestId && (
        <p className="mt-2 text-sm text-muted">
          Request ID: <code className="break-all">{requestId}</code>
        </p>
      )}
      <button
        type="button"
        onClick={() => {
          if (kind === "stale") reloadPage();
          else void router.invalidate();
        }}
        className="mt-4 rounded bg-primary px-4 py-2 text-on-primary"
      >
        {kind === "stale" ? "Reload" : "Retry"}
      </button>
    </div>
  );
}
