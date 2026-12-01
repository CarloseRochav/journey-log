import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import {
  listKpisOptions,
  listMetricsOptions,
} from "../../client/@tanstack/react-query.gen";
import type { KpiOut, MetricOut } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { AddKpiForm } from "./AddKpiForm";
import { KpiRow } from "./KpiRow";

export function KpisPage() {
  const kpis = useQuery(listKpisOptions());
  // The archived ones too: their KPIs stay
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );

  return (
    <>
      <h1 className="text-2xl font-semibold">KPIs</h1>
      {/* Before the error: a failed refetch keeps the old lists */}
      {kpis.data && metrics.data ? (
        <Lists kpis={kpis.data} metrics={metrics.data} />
      ) : kpis.isError || metrics.isError ? (
        <LoadError
          message="The KPIs could not be loaded."
          onRetry={() => {
            if (kpis.isError) void kpis.refetch();
            if (metrics.isError) void metrics.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
    </>
  );
}

interface ListsProps {
  kpis: KpiOut[];
  metrics: MetricOut[];
}

function Lists({ kpis, metrics }: ListsProps) {
  const active = metrics.filter((metric) => !metric.archived);

  return (
    <>
      {kpis.length > 0 ? (
        <ul
          aria-label="KPIs"
          className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white"
        >
          {kpis.map((kpi) => (
            <KpiRow
              key={kpi.id}
              kpi={kpi}
              metric={metrics.find(({ id }) => id === kpi.metric_id)}
            />
          ))}
        </ul>
      ) : (
        <p className="mt-4 text-stone-600">There are no KPIs.</p>
      )}
      <h2 className="mt-8 mb-4 text-xl font-semibold">Add a KPI</h2>
      {active.length > 0 ? (
        <AddKpiForm metrics={active} />
      ) : (
        <p className="text-stone-600">
          A KPI needs an active metric.{" "}
          <Link to="/settings/metrics" className="underline">
            Add one
          </Link>{" "}
          first.
        </p>
      )}
    </>
  );
}
