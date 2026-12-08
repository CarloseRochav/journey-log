import { useQuery } from "@tanstack/react-query";
import { getRouteApi, Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import {
  listKpisOptions,
  listMetricsOptions,
  listTrackersOptions,
} from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { useToday } from "../../lib/today";
import { RangeControls } from "./RangeControls";
import { StudyCard } from "./StudyCard";
import {
  type Bucket,
  DEFAULT_BUCKET,
  type Range,
  resolveRange,
} from "./search";
import { type DashboardData, Widget } from "./Widget";
import { buildWidgets, type DashboardWidget } from "./widgets";

const route = getRouteApi("/_authed/dashboard");

export function DashboardPage() {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const today = useToday();
  const range = resolveRange(search, today);
  const bucket = search.bucket ?? DEFAULT_BUCKET;

  const kpis = useQuery(listKpisOptions());
  const trackers = useQuery(listTrackersOptions());
  // The archived ones too: KPIs and trackers can refer to them
  const metrics = useQuery(
    listMetricsOptions({ query: { include_archived: true } }),
  );
  const queries = [kpis, trackers, metrics];

  return (
    <>
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <RangeControls
        range={range}
        bucket={bucket}
        today={today}
        onChange={(changes) => {
          void navigate({ search: (old) => ({ ...old, ...changes }) });
        }}
      />
      {/* Before the error: a failed refetch keeps the old lists */}
      {kpis.data && trackers.data && metrics.data ? (
        <Sections
          data={{
            kpis: kpis.data,
            trackers: trackers.data,
            metrics: metrics.data,
          }}
          range={range}
          bucket={bucket}
          today={today}
        />
      ) : queries.some(({ isError }) => isError) ? (
        <LoadError
          message="The dashboard could not be loaded."
          onRetry={() => {
            for (const query of queries) {
              if (query.isError) void query.refetch();
            }
          }}
        />
      ) : (
        <Loading />
      )}
      {/* Its own queries: it shows whatever the other sections do */}
      <section aria-labelledby="study" className="mt-8">
        <h2 id="study" className="text-xl font-semibold">
          Study
        </h2>
        <div className="mt-4 grid items-start gap-4 sm:grid-cols-2">
          <StudyCard today={today} />
        </div>
      </section>
    </>
  );
}

interface SectionsProps {
  data: DashboardData;
  range: Range;
  bucket: Bucket;
  today: string;
}

function Sections({ data, ...view }: SectionsProps) {
  const widgets = buildWidgets(data.kpis, data.trackers, data.metrics);

  function section(
    type: DashboardWidget["type"],
    title: string,
    layout: string,
    empty: ReactNode,
  ) {
    const shown = widgets.filter((widget) => widget.type === type);
    return (
      <section aria-labelledby={type} className="mt-8">
        <h2 id={type} className="text-xl font-semibold">
          {title}
        </h2>
        {shown.length > 0 ? (
          <ul
            aria-labelledby={type}
            className={`mt-4 grid items-start gap-4 ${layout}`}
          >
            {shown.map((widget) => (
              <Widget
                key={JSON.stringify(widget.config)}
                widget={widget}
                data={data}
                {...view}
              />
            ))}
          </ul>
        ) : (
          <p className="mt-4 text-muted">{empty}</p>
        )}
      </section>
    );
  }

  return (
    <>
      {section(
        "kpi_card",
        "KPIs",
        "sm:grid-cols-2",
        <>
          There are no KPIs.{" "}
          <Link to="/settings/kpis" className="underline">
            Add one
          </Link>
        </>,
      )}
      {section(
        "abstinence_card",
        "Abstinence",
        "sm:grid-cols-2",
        <>
          There are no active trackers.{" "}
          <Link to="/trackers" className="underline">
            Add one
          </Link>
        </>,
      )}
      {section(
        "metric_chart",
        "Metrics",
        "",
        <>
          No metric is shown on the dashboard.{" "}
          <Link to="/settings/metrics" className="underline">
            Choose which
          </Link>
        </>,
      )}
    </>
  );
}
