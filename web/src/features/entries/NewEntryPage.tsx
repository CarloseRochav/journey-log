import { useQuery } from "@tanstack/react-query";
import { getRouteApi, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { listMetricsOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { todayIn } from "../../lib/dates";
import { EntryForm } from "./EntryForm";

const layout = getRouteApi("/_authed");

export function NewEntryPage() {
  const { user } = layout.useRouteContext();
  const [today] = useState(() => todayIn(user.timezone));
  const navigate = useNavigate();
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );

  return (
    <>
      <h1 className="mb-4 text-2xl font-semibold">New entry</h1>
      {metrics.data ? (
        <EntryForm
          source={today}
          metrics={metrics.data}
          onSaved={({ id }) => {
            void navigate({
              to: "/entries/$entryId",
              params: { entryId: id },
              // Back must not lead to a form for an entry that now exists
              replace: true,
            });
          }}
          onCancel={() => {
            void navigate({ to: "/entries" });
          }}
        />
      ) : metrics.isError ? (
        <LoadError
          message="The metrics could not be loaded."
          onRetry={() => {
            void metrics.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
    </>
  );
}
