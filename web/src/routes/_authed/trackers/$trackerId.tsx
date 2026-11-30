import { createFileRoute } from "@tanstack/react-router";

import { TrackerPage } from "../../../features/trackers/TrackerPage";

export const Route = createFileRoute("/_authed/trackers/$trackerId")({
  component: Tracker,
});

function Tracker() {
  const { trackerId } = Route.useParams();
  // Another tracker must not inherit the open forms of this one
  return <TrackerPage key={trackerId} trackerId={trackerId} />;
}
