import { formatMoment, formatTime } from "../../lib/dates";

interface EntryMomentProps {
  entry: { entry_date: string; entry_time: string | null };
}

/** The date of an entry, with its time when known. */
export function EntryMoment({
  entry: { entry_date: date, entry_time: time },
}: EntryMomentProps) {
  return (
    <time dateTime={time ? `${date}T${formatTime(time)}` : date}>
      {formatMoment(date, time)}
    </time>
  );
}
