import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getHealthOptions } from "../client/@tanstack/react-query.gen";
import type { Health } from "../client/types.gen";

type State = "loading" | "ok" | "degraded" | "unreachable";

const LABELS: Record<State, string> = {
  loading: "Checking the API…",
  ok: "The API is ok",
  degraded: "The API is degraded",
  unreachable: "The API is unreachable",
};

const DOTS: Record<State, string> = {
  loading: "bg-stone-300",
  ok: "bg-green-600",
  degraded: "bg-amber-500",
  unreachable: "bg-red-600",
};

interface View {
  state: State;
  db?: Health["db"];
}

// The API answers within about 2 s. A proxy can hang much longer when the API is gone,
// and the page would keep showing the old status.
const fetchWithTimeout: typeof fetch = (input, init) => {
  const request = new Request(input, init);
  const timeout = AbortSignal.timeout(5_000);
  return fetch(request, { signal: AbortSignal.any([request.signal, timeout]) });
};

export function HealthStatus() {
  const query = useQuery({
    ...getHealthOptions({ fetch: fetchWithTimeout }),
    refetchInterval: 10_000,
    // The next refetch is the retry; waiting for more would delay the bad news
    retry: false,
    // By default an offline browser pauses the query, which would look like loading
    networkMode: "always",
  });

  const current = toView(query);
  // Without data, every refetch makes the query pending again. Keep showing the last
  // result, so the page does not flash "loading" while the API is down.
  const [last, setLast] = useState<View>(current);
  if (
    current.state !== "loading" &&
    (current.state !== last.state || current.db !== last.db)
  ) {
    setLast(current);
  }
  const { state, db } = current.state === "loading" ? last : current;

  return (
    <section className="mt-6 rounded-lg border border-stone-200 bg-white p-4">
      <p role="status" className="flex items-center gap-3 font-medium">
        <span
          aria-hidden="true"
          className={`size-3 rounded-full ${DOTS[state]}`}
        />
        {LABELS[state]}
      </p>
      {db && <p className="mt-1 ml-6 text-sm text-stone-600">Database: {db}</p>}
    </section>
  );
}

// The error is whatever arrived: the API's 503 body, a proxy's error page when the API
// is down, or a network or timeout error. Only the first has a status.
function toView({
  data,
  error,
}: {
  data: Health | undefined;
  error: Partial<Health> | null;
}): View {
  // Before data: a failed refetch keeps the old data
  if (error) {
    return error.status === "degraded"
      ? { state: "degraded", db: error.db }
      : { state: "unreachable" };
  }
  if (!data) return { state: "loading" };
  return data.status === "ok"
    ? { state: "ok", db: data.db }
    : { state: "unreachable" };
}
