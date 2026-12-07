import { createFileRoute } from "@tanstack/react-router";

import { parseSearchPageSearch } from "../../../features/study/search";
import { SearchPage } from "../../../features/study/SearchPage";

export const Route = createFileRoute("/_authed/study/search")({
  validateSearch: parseSearchPageSearch,
  component: Search,
});

function Search() {
  const { q } = Route.useSearch();
  return <SearchPage q={q ?? ""} />;
}
