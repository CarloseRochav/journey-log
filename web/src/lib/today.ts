import { useQuery } from "@tanstack/react-query";
import { getRouteApi } from "@tanstack/react-router";
import { useSyncExternalStore } from "react";

import { todayIn } from "./dates";
import { meOptions } from "./me";

const layout = getRouteApi("/_authed");

/** Today in the user's time zone, also after midnight. Only below the layout. */
export function useToday(): string {
  const { user: checked } = layout.useRouteContext();
  const { data: user = checked } = useQuery(meOptions);
  return useSyncExternalStore(subscribe, () => todayIn(user.timezone));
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
