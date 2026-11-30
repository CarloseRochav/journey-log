import { createFileRoute } from "@tanstack/react-router";

import { NewEntryPage } from "../../../features/entries/NewEntryPage";

export const Route = createFileRoute("/_authed/entries/new")({
  component: NewEntryPage,
});
