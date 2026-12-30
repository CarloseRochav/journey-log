import type { NotAuthenticated } from "../client/types.gen";

/** No answer at all: no network, a server that is gone, or the time ran out. */
export class Unreachable extends Error {
  constructor(cause: unknown) {
    super("The server did not answer", { cause });
    this.name = "Unreachable";
  }
}

/**
 * A proxy can hang for a minute when the API is gone. A failure without an answer becomes
 * Unreachable: a plain TypeError could as well be a bug of the page.
 */
export function fetchWithTimeout(ms: number): typeof fetch {
  return async (input, init) => {
    const request = new Request(input, init);
    const timeout = AbortSignal.timeout(ms);
    try {
      return await fetch(request, {
        signal: AbortSignal.any([request.signal, timeout]),
      });
    } catch (error) {
      // Cancelled by the caller, as when a query is no longer wanted: not a failure
      if (request.signal.aborted) throw error;
      throw new Unreachable(error);
    }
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

/**
 * The server said it is unavailable (the API's 503, nginx's 502 and 504), or did not answer.
 * The client throws a body that is not JSON as text: a proxy's own page.
 */
export function isUnavailable(error: unknown): boolean {
  if (error instanceof Unreachable || typeof error === "string") return true;
  return (
    typeof error === "object" &&
    error !== null &&
    "detail" in error &&
    error.detail === "unavailable"
  );
}

/**
 * The retry rule of queries. Not after a 401, which ends the session, nor when the server is
 * unavailable: the client's fetch has already waited for it (resilientFetch.ts), and the error
 * offers a retry of its own.
 */
export function shouldRetry(failures: number, error: unknown): boolean {
  return !isNotAuthenticated(error) && !isUnavailable(error) && failures < 3;
}
