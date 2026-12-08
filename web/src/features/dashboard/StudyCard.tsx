import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { getStudyWeekTotalsOptions } from "../../client/@tanstack/react-query.gen";
import { minutes, notes, weekStartOf } from "../study/log";
import { StreakSummary } from "../study/StreakSummary";
import { PartError, PartLoading } from "./PartError";

interface StudyCardProps {
  today: string;
}

/** This week's study, from Monday to today, and the learning-day streak. */
export function StudyCard({ today }: StudyCardProps) {
  const week = useQuery(
    getStudyWeekTotalsOptions({
      query: { from: weekStartOf(today), to: today },
    }),
  );
  // The range is in one week, so there is one row
  const totals = week.data?.[0];

  return (
    <div className="min-w-0 rounded-lg border border-border bg-surface p-4">
      <h3 className="font-medium">
        <Link to="/study/log" className="underline">
          This week
        </Link>
      </h3>
      {/* Before the error: a failed refetch keeps the old totals */}
      {week.data ? (
        <p>
          <span className="text-2xl">{minutes(totals?.minutes ?? 0)}</span>{" "}
          <span className="text-sm text-muted">
            · {notes(totals?.notes ?? 0)}
          </span>
        </p>
      ) : week.isError ? (
        <PartError
          message="This week's study could not be loaded."
          onRetry={() => {
            void week.refetch();
          }}
        />
      ) : (
        <PartLoading />
      )}
      <div className="mt-3">
        <StreakSummary />
      </div>
    </div>
  );
}
