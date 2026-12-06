import { createFileRoute } from "@tanstack/react-router";

import { TrashPage } from "../../../features/study/TrashPage";

export const Route = createFileRoute("/_authed/study/trash")({
  component: TrashPage,
});
