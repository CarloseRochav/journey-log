// Waiting for a server that does not answer (spec 09): one poll of the health check for every
// request that waits, and the state behind "Waking up the server…".

import { fetchWithTimeout } from "./api";

/** How long a request waits for the server, from its first failure. */
export const WAKE_LIMIT_MS = 90_000;
export const POLL_MS = 3_000;

const fetchHealth = fetchWithTimeout(5_000);

let waiting = 0;
const listeners = new Set<() => void>();

function changeWaiting(by: number) {
  waiting += by;
  for (const listener of listeners) listener();
}

export function subscribeWaking(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function isWaking(): boolean {
  return waiting > 0;
}

/** Shows the waiting state until the returned function is called. */
export function startWaiting(): () => void {
  changeWaiting(1);
  return () => {
    changeWaiting(-1);
  };
}

/** Resolves after the time, or at once when the signal is aborted. */
function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done);
  });
}

async function isHealthy(): Promise<boolean> {
  try {
    const response = await fetchHealth(
      new URL("/api/health", window.location.href),
    );
    if (!response.ok) return false;
    const health = (await response.json()) as { status?: unknown } | null;
    return health?.status === "ok";
  } catch {
    // No answer, or a proxy's page
    return false;
  }
}

// Shared: a page has many queries, and one poll is enough for all of them
let poll: Promise<boolean> | undefined;
let lastPoll = -Infinity;

function pollOnce(): Promise<boolean> {
  poll ??= (async () => {
    lastPoll = Date.now();
    try {
      return await isHealthy();
    } finally {
      poll = undefined;
    }
  })();
  return poll;
}

/**
 * Whether the server answered its health check before the deadline (a Date.now()). False when
 * the time is over or the signal is aborted. Never two polls within POLL_MS, also when the
 * check is fine but the request keeps failing.
 */
export async function serverAwake(
  deadline: number,
  signal: AbortSignal,
): Promise<boolean> {
  for (;;) {
    const now = Date.now();
    if (signal.aborted || now >= deadline) return false;
    // The device's clock was set back: the last poll tells nothing
    if (lastPoll > now) lastPoll = -Infinity;
    const pause = poll ? 0 : lastPoll + POLL_MS - now;
    if (pause > 0) {
      await sleep(Math.min(pause, deadline - now), signal);
      continue;
    }
    // The poll goes on for the others when this request stops waiting
    const over = new AbortController();
    const stop = () => {
      over.abort();
    };
    signal.addEventListener("abort", stop);
    try {
      const healthy = await Promise.race([
        pollOnce(),
        sleep(deadline - now, over.signal).then(() => false),
      ]);
      if (healthy) return true;
    } finally {
      signal.removeEventListener("abort", stop);
      over.abort();
    }
  }
}
