import { useQuery } from "@tanstack/react-query";

import { getStudyStreakOptions } from "../../client/@tanstack/react-query.gen";
import { PartError, PartLoading } from "../dashboard/PartError";
import { days } from "./log";

/** Learning days in a row: a day with a note. */
export function StreakSummary() {
  const streak = useQuery(getStudyStreakOptions());

  // Before the error: a failed refetch keeps the old streak
  if (streak.data) {
    return (
      <p>
        <span className="text-2xl">{days(streak.data.current_days)}</span>{" "}
        <span className="text-sm text-muted">
          in a row · Longest: {days(streak.data.longest_days)}
        </span>
      </p>
    );
  }
  if (streak.isError) {
    return (
      <PartError
        message="The streak could not be loaded."
        onRetry={() => {
          void streak.refetch();
        }}
      />
    );
  }
  return <PartLoading />;
}
