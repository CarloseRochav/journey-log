import { createFileRoute } from "@tanstack/react-router";

import { MetricsPage } from "../../../features/metrics/MetricsPage";

export const Route = createFileRoute("/_authed/settings/metrics")({
  component: MetricsPage,
});
