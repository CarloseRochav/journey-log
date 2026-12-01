import { createFileRoute } from "@tanstack/react-router";

import { DashboardPage } from "../../features/dashboard/DashboardPage";
import { parseSearch } from "../../features/dashboard/search";

export const Route = createFileRoute("/_authed/dashboard")({
  validateSearch: parseSearch,
  component: DashboardPage,
});
