import { useQuery } from "@tanstack/react-query";
import { getRouteApi } from "@tanstack/react-router";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  getStudyLogOptions,
  getStudyWeekTotalsOptions,
} from "../../client/@tanstack/react-query.gen";
import type { StudyWeek } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { formatDate } from "../../lib/dates";
import { useToday } from "../../lib/today";
import { PartError, PartLoading } from "../dashboard/PartError";
import {
  DEFAULT_WEEKS,
  lastWeeks,
  minutes,
  notes,
  WEEK_CHOICES,
  type Weeks,
} from "./log";
import { StreakSummary } from "./StreakSummary";

// The theme's variables: SVG attributes resolve them like CSS
const SERIES = "var(--color-chart)";
const GRID = "var(--color-border)";
const TEXT = "var(--color-muted)";
const CURSOR = "var(--color-subtle)";

const route = getRouteApi("/_authed/study/log");

export function LogPage() {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const today = useToday();
  const weeks = search.weeks ?? DEFAULT_WEEKS;
  const range = lastWeeks(today, weeks);

  return (
    <>
      <h1 className="text-2xl font-semibold">Study log</h1>
      <div className="mt-4">
        <StreakSummary />
      </div>
      <fieldset className="mt-6 flex flex-wrap items-center gap-2">
        <legend className="sr-only">Weeks shown</legend>
        {WEEK_CHOICES.map((choice) => (
          <button
            key={choice}
            type="button"
            aria-pressed={choice === weeks}
            className="rounded border border-border-strong px-3 py-1 text-sm aria-pressed:bg-subtle"
            onClick={() => {
              void navigate({
                search: {
                  weeks: choice === DEFAULT_WEEKS ? undefined : choice,
                },
              });
            }}
          >
            {choice} weeks
          </button>
        ))}
      </fieldset>
      <section aria-labelledby="weekly" className="mt-6">
        <h2 id="weekly" className="text-xl font-semibold">
          Minutes per week
        </h2>
        <WeeklyMinutes range={range} weeks={weeks} />
      </section>
      <section aria-labelledby="days" className="mt-8">
        <h2 id="days" className="text-xl font-semibold">
          Notes by date
        </h2>
        <Days range={range} />
      </section>
    </>
  );
}

interface RangeProps {
  range: { from: string; to: string };
}

function WeeklyMinutes({ range, weeks }: RangeProps & { weeks: Weeks }) {
  const totals = useQuery(getStudyWeekTotalsOptions({ query: range }));
  const { data } = totals;

  if (data) {
    const label = `Minutes of study per week, the last ${String(weeks)} weeks`;
    return (
      <figure aria-label={label} className="mt-3 min-w-0">
        <div className="h-52">
          <ResponsiveContainer width="100%" height="100%">
            {plot(data)}
          </ResponsiveContainer>
        </div>
        <details className="text-sm">
          <summary className="cursor-pointer text-muted">Show values</summary>
          <table className="mt-2">
            <thead>
              <tr className="text-left text-muted">
                <th className="pr-4 font-normal">Week of</th>
                <th className="pr-4 font-normal">Minutes</th>
                <th className="font-normal">Notes</th>
              </tr>
            </thead>
            <tbody>
              {data.map((week) => (
                <tr key={week.week_start}>
                  <td className="pr-4">{formatDate(week.week_start)}</td>
                  <td className="pr-4">{minutes(week.minutes)}</td>
                  <td>{week.notes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </figure>
    );
  }
  return (
    // The height of the chart, so the page does not jump
    <div className="mt-3 flex h-52 items-center justify-center">
      {totals.isError ? (
        <PartError
          message="The weekly minutes could not be loaded."
          onRetry={() => {
            void totals.refetch();
          }}
        />
      ) : (
        <PartLoading />
      )}
    </div>
  );
}

/** Not a component: Recharts must see the chart as the child of its container. */
function plot(data: StudyWeek[]) {
  return (
    <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
      <CartesianGrid vertical={false} stroke={GRID} />
      <XAxis
        dataKey="week_start"
        tickFormatter={(start: string) => formatDate(start)}
        tick={{ fill: TEXT, fontSize: 12 }}
        tickLine={false}
        axisLine={{ stroke: GRID }}
        minTickGap={24}
      />
      <YAxis
        width="auto"
        allowDecimals={false}
        tick={{ fill: TEXT, fontSize: 12 }}
        tickLine={false}
        axisLine={false}
      />
      <Tooltip
        isAnimationActive={false}
        cursor={{ fill: CURSOR }}
        content={({ active, label }) => {
          const week = data.find(({ week_start }) => week_start === label);
          if (!active || !week) return null;
          return (
            <div className="rounded border border-border-strong bg-surface px-3 py-2 text-sm shadow">
              <p className="text-muted">
                Week of {formatDate(week.week_start)}
              </p>
              <p className="font-medium">{minutes(week.minutes)}</p>
              <p className="text-muted">{notes(week.notes)}</p>
            </div>
          );
        }}
      />
      <Bar
        dataKey="minutes"
        fill={SERIES}
        maxBarSize={24}
        radius={[4, 4, 0, 0]}
        isAnimationActive={false}
      />
    </BarChart>
  );
}

function Days({ range }: RangeProps) {
  const log = useQuery(getStudyLogOptions({ query: range }));

  if (log.data) {
    if (log.data.length === 0) {
      return <p className="mt-4 text-muted">No notes in these weeks.</p>;
    }
    return (
      <ul className="mt-4 flex flex-col gap-2">
        {log.data.map((day) => (
          <li key={day.day} className="flex flex-wrap gap-x-3">
            <span className="font-medium">{formatDate(day.day)}</span>
            <span className="text-muted">
              {notes(day.notes)} · {minutes(day.minutes)}
            </span>
          </li>
        ))}
      </ul>
    );
  }
  if (log.isError) {
    return (
      <LoadError
        message="The study log could not be loaded."
        onRetry={() => {
          void log.refetch();
        }}
      />
    );
  }
  return <Loading />;
}
