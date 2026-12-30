import {
  createColumnHelper,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import { Link } from "@tanstack/react-router";

import type { EntrySummary } from "../../client/types.gen";
import { formatDate, formatMoment, formatTime } from "../../lib/dates";
import { byDate } from "./byDate";

// No sorting: it would sort only the pages that are loaded
const features = tableFeatures({});
const helper = createColumnHelper<typeof features, EntrySummary>();
const columns = helper.columns([
  helper.accessor("entry_time", {
    header: "Time",
    cell: ({ row: { original: entry } }) => (
      <Link
        to="/entries/$entryId"
        params={{ entryId: entry.id }}
        // The date is in the heading, which a list of links does not have
        aria-label={
          entry.entry_time
            ? formatMoment(entry.entry_date, entry.entry_time)
            : `No time, ${formatDate(entry.entry_date)}`
        }
        className="whitespace-nowrap underline"
      >
        {entry.entry_time ? formatTime(entry.entry_time) : "No time"}
      </Link>
    ),
  }),
  helper.accessor("title", {
    header: "Title",
    cell: ({ getValue }) => getValue(),
  }),
  helper.accessor("tags", {
    header: "Tags",
    cell: ({ getValue }) => getValue().join(", "),
  }),
]);

/**
 * All loaded entries, in the order of the API: a date that goes on in the next page has one
 * heading. They must be the same array until they change.
 */
export function EntriesTable({ entries }: { entries: EntrySummary[] }) {
  const table = useTable({
    features,
    columns,
    data: entries,
    getRowId: ({ id }) => id,
  });
  const groups = byDate(
    table.getRowModel().rows,
    ({ original }) => original.entry_date,
  );

  return (
    <table className="mt-4 w-full border border-border bg-surface text-left">
      <caption className="sr-only">Entries by date, newest first</caption>
      <thead>
        {table.getHeaderGroups().map((group) => (
          <tr key={group.id}>
            {group.headers.map((header) => (
              <th key={header.id} scope="col" className="px-3 py-2 font-medium">
                <table.FlexRender header={header} />
              </th>
            ))}
          </tr>
        ))}
      </thead>
      {groups.map(({ date, items }) => (
        <tbody key={date}>
          <tr className="border-t border-border bg-subtle">
            <th
              scope="rowgroup"
              colSpan={columns.length}
              className="px-3 py-2 font-medium"
            >
              <time dateTime={date}>{formatDate(date)}</time>
            </th>
          </tr>
          {items.map((row) => (
            <tr key={row.id} className="border-t border-border align-top">
              {row.getAllCells().map((cell) => (
                <td key={cell.id} className="px-3 py-2 wrap-anywhere">
                  <table.FlexRender cell={cell} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      ))}
    </table>
  );
}
