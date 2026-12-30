import { useQuery } from "@tanstack/react-query";
import { getRouteApi } from "@tanstack/react-router";
import { useSyncExternalStore } from "react";

import { formatInstant, nowTimeIn, todayIn } from "./dates";
import { meOptions } from "./me";

const layout = getRouteApi("/_authed");

/** Today in the user's time zone, also after midnight. Only below the layout. */
export function useToday(): string {
  const { user: checked } = layout.useRouteContext();
  const { data: user = checked } = useQuery(meOptions);
  return useSyncExternalStore(subscribe, () => todayIn(user.timezone));
}

/** Reads the time of day in the user's time zone, at the moment it is called. */
export function useNowTime(): () => string {
  const { user: checked } = layout.useRouteContext();
  const { data: user = checked } = useQuery(meOptions);
  return () => nowTimeIn(user.timezone);
}

/** Formats a timestamp of the API in the user's time zone. */
export function useFormatInstant(): (timestamp: string) => string {
  const { user: checked } = layout.useRouteContext();
  const { data: user = checked } = useQuery(meOptions);
  return (timestamp) => formatInstant(user.timezone, timestamp);
}

function subscribe(onChange: () => void): () => void {
  const timer = setInterval(onChange, 30_000);
  // A hidden page's timers are late
  document.addEventListener("visibilitychange", onChange);
  return () => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", onChange);
  };
}
