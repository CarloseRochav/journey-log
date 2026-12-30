import { useSyncExternalStore } from "react";

import { isWaking, subscribeWaking } from "../lib/waking";

/** Shown on every page while a request waits for the server (spec 09). */
export function WakingUp() {
  const waking = useSyncExternalStore(subscribeWaking, isWaking);
  return (
    // Always there: a screen reader announces only what is added to it. Sticky: the button
    // that was pressed can be far down the page
    <div aria-live="polite" className="sticky top-0 z-10">
      {waking && (
        <p className="border-b border-border bg-surface px-4 py-2 text-center text-sm">
          Waking up the server…
        </p>
      )}
    </div>
  );
}
