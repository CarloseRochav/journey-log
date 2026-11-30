import { createFileRoute } from "@tanstack/react-router";

import { EntriesPage } from "../../../features/entries/EntriesPage";
import { parseSearch } from "../../../features/entries/search";

export const Route = createFileRoute("/_authed/entries/")({
  validateSearch: parseSearch,
  component: EntriesPage,
});
