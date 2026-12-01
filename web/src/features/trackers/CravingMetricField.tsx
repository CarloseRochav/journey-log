import { useQuery } from "@tanstack/react-query";

import { listMetricsOptions } from "../../client/@tanstack/react-query.gen";
import { type FieldState, SelectField } from "../../components/formFields";
import { LoadError, Loading } from "../../components/LoadError";
import { nameOf } from "../metrics/metricForm";

interface CravingMetricFieldProps {
  field: FieldState<string>;
  /** The metric linked when the form opened: offered also when archived */
  linkedId?: string | null;
  error?: string | undefined;
}

/** Only with the metrics: without them a linked tracker would look like an unlinked one. */
export function CravingMetricField({
  field,
  linkedId,
  error,
}: CravingMetricFieldProps) {
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );

  // Before the error: a failed refetch keeps the old list
  if (metrics.data) {
    const options: Record<string, string> = { "": "None" };
    for (const metric of metrics.data) {
      const { id, archived } = metric;
      // The chosen one too: it may have been archived since
      if (!archived || id === linkedId || id === field.state.value) {
        options[id] = nameOf(metric);
      }
    }
    return (
      <SelectField
        field={field}
        label="Craving metric (optional)"
        hint="Its trend is shown with the tracker on the dashboard."
        options={options}
        error={error}
      />
    );
  }
  if (metrics.isError) {
    return (
      <LoadError
        message="The craving metrics could not be loaded."
        onRetry={() => {
          void metrics.refetch();
        }}
      />
    );
  }
  return <Loading />;
}
