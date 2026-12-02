import { useQuery } from "@tanstack/react-query";
import { type SubmitEvent, useState } from "react";

import { listTagsOptions } from "../../client/@tanstack/react-query.gen";
import { Field } from "../../components/Field";
import { type EntriesSearch, isFiltered, parseSearch } from "./search";

interface EntryFiltersProps {
  /** The inputs start with it: give a new key when it changes */
  search: EntriesSearch;
  onChange: (search: EntriesSearch) => void;
}

export function EntryFilters({ search, onChange }: EntryFiltersProps) {
  const [problem, setProblem] = useState<string>();
  const tags = useQuery(listTagsOptions());
  // The tag in the URL may be unused, or the tags still loading
  const names = new Set([
    ...(search.tag ? [search.tag] : []),
    ...(tags.data ?? []),
  ]);

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = parseSearch(
      Object.fromEntries(new FormData(event.currentTarget)),
    );
    if (next.from && next.to && next.from > next.to) {
      setProblem("The end is before the start.");
      return;
    }
    setProblem(undefined);
    onChange(next);
  }

  return (
    <form
      aria-label="Filter entries"
      onSubmit={submit}
      className="mt-4 flex flex-col gap-4"
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="From">
          {(control) => (
            <input
              {...control}
              type="date"
              name="from"
              max="9999-12-31"
              defaultValue={search.from}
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
              defaultValue={search.to}
            />
          )}
        </Field>
        <Field
          label="Tag"
          error={
            tags.isError && !tags.data
              ? "The tags could not be loaded."
              : undefined
          }
        >
          {(control) => (
            <select {...control} name="tag" defaultValue={search.tag ?? ""}>
              <option value="">All</option>
              {Array.from(names, (name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <div className="flex gap-2">
        <button
          type="submit"
          className="rounded border border-border-strong bg-surface px-3 py-1 text-sm"
        >
          Apply
        </button>
        {isFiltered(search) && (
          <button
            type="button"
            onClick={() => {
              onChange({});
            }}
            className="rounded border border-border-strong bg-surface px-3 py-1 text-sm"
          >
            Clear
          </button>
        )}
      </div>
    </form>
  );
}
