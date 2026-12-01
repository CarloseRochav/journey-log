export const MILESTONES = [7, 30, 90, 180, 365];

interface Milestones {
  achieved: number[];
  /** Undefined after the last one */
  next: { days: number; left: number; progress: number } | undefined;
}

/** The milestones of a run of days. The progress is a share of the next one, from 0 to 1. */
export function milestonesOf(days: number): Milestones {
  const next = MILESTONES.find((milestone) => milestone > days);
  return {
    achieved: MILESTONES.filter((milestone) => milestone <= days),
    next:
      next === undefined
        ? undefined
        : { days: next, left: next - days, progress: days / next },
  };
}
