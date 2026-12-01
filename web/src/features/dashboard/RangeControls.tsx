import { type SubmitEvent, useState } from "react";

import { Field } from "../../components/Field";
import {
  type Bucket,
  BUCKETS,
  checkRange,
  type DashboardSearch,
  fillRange,
  lastDays,
  parseSearch,
  PRESETS,
  type Range,
} from "./search";

const BUCKET_ORDER: Bucket[] = ["day", "week", "month"];

const BUTTON =
  "rounded border border-stone-300 bg-white px-3 py-1 text-sm aria-pressed:border-stone-900 aria-pressed:bg-stone-900 aria-pressed:text-white";

interface RangeControlsProps {
  /** The inputs start with it: give a new key when it changes */
  range: Range;
  bucket: Bucket;
  today: string;
  onChange: (changes: DashboardSearch) => void;
}

export function RangeControls({
  range,
  bucket,
  today,
  onChange,
}: RangeControlsProps) {
  const [problem, setProblem] = useState<string>();

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const { from, to } = parseSearch(
      Object.fromEntries(new FormData(event.currentTarget)),
    );
    const found = checkRange(fillRange({ from, to }, today));
    setProblem(found);
    if (found === undefined) onChange({ from, to });
  }

  return (
    <div className="mt-4 flex flex-col gap-4">
      <div className="flex flex-wrap justify-between gap-3">
        <div role="group" aria-label="Range" className="flex flex-wrap gap-2">
          {PRESETS.map(({ label, name, days }) => {
            const preset = lastDays(today, days);
            return (
              <button
                key={label}
                type="button"
                aria-label={name}
                aria-pressed={
                  preset.from === range.from && preset.to === range.to
                }
                onClick={() => {
                  onChange(preset);
                }}
                className={BUTTON}
              >
                {label}
              </button>
            );
          })}
        </div>
        <div role="group" aria-label="Group by" className="flex gap-2">
          {BUCKET_ORDER.map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={value === bucket}
              onClick={() => {
                onChange({ bucket: value });
              }}
              className={BUTTON}
            >
              {BUCKETS[value]}
            </button>
          ))}
        </div>
      </div>
      <form
        aria-label="Custom range"
        onSubmit={submit}
        className="flex flex-col gap-4"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="From">
            {(control) => (
              <input
                {...control}
                type="date"
                name="from"
                max="9999-12-31"
                defaultValue={range.from}
              />
            )}
          </Field>
          <Field label="To" error={problem}>
            {(control) => (
              <input
                {...control}
                type="date"
                name="to"
                max="9999-12-31"
                defaultValue={range.to}
              />
            )}
          </Field>
        </div>
        <button type="submit" className={`${BUTTON} self-start`}>
          Apply
        </button>
      </form>
    </div>
  );
}
