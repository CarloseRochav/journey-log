import type { EntryChanges, MetricOut } from "../../client/types.gen";
import { formatTime } from "../../lib/dates";
import { formatValue } from "./formatValue";

interface ShownChange {
  key: string;
  label: string;
  /** Blank is nothing: no text, time, tags or value */
  before: string;
  after: string;
}

/** The changed fields of one save, in the order of the form, as text. */
export function changesOf(
  { entry_time, title, tags, body, metrics: values }: EntryChanges,
  metrics: MetricOut[],
): ShownChange[] {
  const shown: ShownChange[] = [];
  function add<T>(
    key: string,
    label: string,
    change: { from: T; to: T } | null | undefined,
    text: (value: T) => string,
  ) {
    if (!change) return;
    const { from, to } = change;
    shown.push({ key, label, before: text(from), after: text(to) });
  }

  add("entry_time", "Time", entry_time, (time) =>
    time ? formatTime(time) : "",
  );
  add("title", "Title", title, (text) => text);
  add("body", "Text", body, (text) => text);
  add("tags", "Tags", tags, (names) => names.join(", "));
  for (const metric of metrics) {
    add(metric.id, metric.name, values?.[metric.id], (value) =>
      value === null ? "" : formatValue(metric, value),
    );
  }
  return shown;
}
