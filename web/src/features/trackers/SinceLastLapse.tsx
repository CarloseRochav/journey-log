import { formatDuration } from "./runs";

/** The time since the last lapse, to the minute; nothing when that lapse's time is unknown. */
export function SinceLastLapse({ minutes }: { minutes: number | null }) {
  const duration = formatDuration(minutes);
  if (duration === undefined) return null;
  return <p className="text-sm text-muted">{duration} since the last lapse</p>;
}
