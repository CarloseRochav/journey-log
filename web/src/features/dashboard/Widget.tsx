import type { ReactNode } from "react";

import type { KpiOut, MetricOut, TrackerOut } from "../../client/types.gen";
import { AbstinenceCard } from "./AbstinenceCard";
import { KpiCard } from "./KpiCard";
import { MetricCard } from "./MetricCard";
import type { Bucket, Range } from "./search";
import type { DashboardWidget } from "./widgets";

/** What the configs of the widgets refer to. */
export interface DashboardData {
  kpis: KpiOut[];
  trackers: TrackerOut[];
  /** With the archived ones */
  metrics: MetricOut[];
}

interface WidgetProps {
  widget: DashboardWidget;
  data: DashboardData;
  range: Range;
  bucket: Bucket;
  today: string;
}

/** Nothing when what it refers to is gone. */
export function Widget({ widget, data, range, bucket, today }: WidgetProps) {
  switch (widget.type) {
    case "kpi_card": {
      const kpi = data.kpis.find(({ id }) => id === widget.config.kpi_id);
      if (!kpi) return null;
      const metric = data.metrics.find(({ id }) => id === kpi.metric_id);
      return (
        <Card>
          <KpiCard kpi={kpi} metric={metric} today={today} />
        </Card>
      );
    }
    case "abstinence_card": {
      const tracker = data.trackers.find(
        ({ id }) => id === widget.config.tracker_id,
      );
      if (!tracker) return null;
      const cravingMetric = data.metrics.find(
        ({ id }) => id === tracker.craving_metric_id,
      );
      return (
        <Card>
          <AbstinenceCard
            tracker={tracker}
            cravingMetric={cravingMetric}
            range={range}
            bucket={bucket}
          />
        </Card>
      );
    }
    case "metric_chart": {
      const metric = data.metrics.find(
        ({ id }) => id === widget.config.metric_id,
      );
      if (!metric) return null;
      return (
        <Card>
          <MetricCard
            metric={metric}
            chart={widget.config.chart}
            range={range}
            bucket={bucket}
            today={today}
          />
        </Card>
      );
    }
  }
}

function Card({ children }: { children: ReactNode }) {
  return (
    <li className="min-w-0 rounded-lg border border-stone-200 bg-white p-4">
      {children}
    </li>
  );
}
