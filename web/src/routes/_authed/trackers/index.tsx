import { createFileRoute } from "@tanstack/react-router";

import { TrackersPage } from "../../../features/trackers/TrackersPage";

export const Route = createFileRoute("/_authed/trackers/")({
  component: TrackersPage,
});
