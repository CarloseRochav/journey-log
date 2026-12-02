import { createFileRoute } from "@tanstack/react-router";

import { DataPage } from "../../../features/data/DataPage";

export const Route = createFileRoute("/_authed/settings/data")({
  component: DataPage,
});
