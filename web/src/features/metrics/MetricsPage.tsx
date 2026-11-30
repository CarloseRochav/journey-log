import { useQuery } from "@tanstack/react-query";

import { listMetricsOptions } from "../../client/@tanstack/react-query.gen";
import type { MetricOut } from "../../client/types.gen";
import { AddMetricForm } from "./AddMetricForm";
import { MetricRow } from "./MetricRow";

export function MetricsPage() {
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );

  return (
    <>
      <h1 className="text-2xl font-semibold">Metrics</h1>
      {/* Before the error: a failed refetch keeps the old list */}
      {metrics.data ? (
        <Lists metrics={metrics.data} />
      ) : metrics.isError ? (
        <div role="alert" className="mt-4">
          <p>The metrics could not be loaded.</p>
          <button
            type="button"
            onClick={() => {
              void metrics.refetch();
            }}
            className="mt-4 rounded bg-stone-900 px-4 py-2 text-white"
          >
            Retry
          </button>
        </div>
      ) : (
        <p role="status" className="mt-4 text-stone-600">
          Loading…
        </p>
      )}
    </>
  );
}

function Lists({ metrics }: { metrics: MetricOut[] }) {
  const active = metrics.filter((metric) => !metric.archived);
  const archived = metrics.filter((metric) => metric.archived);

  return (
    <>
      {active.length > 0 ? (
        <MetricList label="Active metrics" metrics={active} />
      ) : (
        <p className="mt-4 text-stone-600">There are no active metrics.</p>
      )}
      <h2 className="mt-8 mb-4 text-xl font-semibold">Add a metric</h2>
      <AddMetricForm />
      {archived.length > 0 && (
        <>
          <h2 className="mt-8 text-xl font-semibold">Archived</h2>
          <MetricList label="Archived metrics" metrics={archived} />
        </>
      )}
    </>
  );
}

interface MetricListProps {
  label: string;
  metrics: MetricOut[];
}

function MetricList({ label, metrics }: MetricListProps) {
  return (
    <ul
      aria-label={label}
      className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white"
    >
      {metrics.map((metric) => (
        <MetricRow key={metric.id} metric={metric} />
      ))}
    </ul>
  );
}
