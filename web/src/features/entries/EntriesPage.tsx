import { useInfiniteQuery } from "@tanstack/react-query";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useMemo } from "react";

import { listEntriesInfiniteOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { isNotAuthenticated } from "../../lib/api";
import { EntriesTable } from "./EntriesTable";
import { EntryFilters } from "./EntryFilters";
import { isFiltered } from "./search";

const route = getRouteApi("/_authed/entries/");

export function EntriesPage() {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const { data, ...query } = useInfiniteQuery({
    ...listEntriesInfiniteOptions({ query: search }),
    // Not null, which the generated function takes for an object
    initialPageParam: {},
    getNextPageParam: (page) => page.next_cursor,
  });
  const entries = useMemo(
    () => data?.pages.flatMap((page) => page.items),
    [data],
  );

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Entries</h1>
        <Link
          to="/entries/new"
          className="rounded bg-primary px-4 py-2 text-on-primary"
        >
          New entry
        </Link>
      </div>
      <EntryFilters
        key={JSON.stringify(search)}
        search={search}
        onChange={(next) => {
          void navigate({ search: next });
        }}
      />
      {/* Before the error: a failed refetch keeps the old list */}
      {entries ? (
        entries.length > 0 ? (
          <EntriesTable entries={entries} />
        ) : (
          <p className="mt-4 text-muted">
            {isFiltered(search)
              ? "No entry matches."
              : "There are no entries yet."}
          </p>
        )
      ) : query.isError ? (
        <LoadError
          message="The entries could not be loaded."
          onRetry={() => {
            void query.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
      {query.isFetchNextPageError && !isNotAuthenticated(query.error) && (
        <p role="alert" className="mt-4 text-danger">
          Older entries could not be loaded. Try again.
        </p>
      )}
      {query.hasNextPage && (
        <button
          type="button"
          disabled={query.isFetchingNextPage}
          onClick={() => {
            void query.fetchNextPage();
          }}
          className="mt-4 rounded border border-border-strong bg-surface px-4 py-2 disabled:opacity-50"
        >
          {query.isFetchingNextPage ? "Loading…" : "Load older"}
        </button>
      )}
    </>
  );
}
