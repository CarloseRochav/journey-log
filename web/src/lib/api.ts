import type { NotAuthenticated } from "../client/types.gen";

/** A proxy can hang for a minute when the API is gone. */
export function fetchWithTimeout(ms: number): typeof fetch {
  return (input, init) => {
    const request = new Request(input, init);
    const timeout = AbortSignal.timeout(ms);
    return fetch(request, {
      signal: AbortSignal.any([request.signal, timeout]),
    });
  };
}

/** Takes anything: the client throws whatever arrived, also a proxy's error page. */
export function isNotAuthenticated(error: unknown): error is NotAuthenticated {
  return (
    typeof error === "object" &&
    error !== null &&
    "detail" in error &&
    error.detail === ("not_authenticated" satisfies NotAuthenticated["detail"])
  );
}
