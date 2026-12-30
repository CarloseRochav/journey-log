import type { EntryOut, MetricOut } from "../../client/types.gen";
import { toNumber } from "../../lib/validate";

/** What is typed and not saved: metric id -> the text of its input. */
export type Edits = Record<string, string>;

/** The text of a metric's input before it is edited. */
export function loadedText(entry: EntryOut | undefined, id: string): string {
  const value = entry?.metrics[id];
  return value === undefined ? "" : String(value);
}

/** Only what differs, so saving does not undo a value logged elsewhere. */
export function changesOf(
  edits: Edits,
  metrics: MetricOut[],
  entry: EntryOut | undefined,
): Record<string, number | null> {
  const changes: Record<string, number | null> = {};
  for (const { id } of metrics) {
    const text = edits[id];
    if (text === undefined) continue;
    const value = toNumber(text);
    if (value !== (entry?.metrics[id] ?? null)) changes[id] = value;
  }
  return changes;
}
