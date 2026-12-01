import { createFileRoute } from "@tanstack/react-router";

import { KpisPage } from "../../../features/kpis/KpisPage";

export const Route = createFileRoute("/_authed/settings/kpis")({
  component: KpisPage,
});
