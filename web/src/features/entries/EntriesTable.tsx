import {
  createColumnHelper,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import { Link } from "@tanstack/react-router";

import type { EntrySummary } from "../../client/types.gen";
import { formatDate } from "../../lib/dates";

// No sorting: it would sort only the pages that are loaded
const features = tableFeatures({});
const helper = createColumnHelper<typeof features, EntrySummary>();
const columns = helper.columns([
  helper.accessor("entry_date", {
    header: "Date",
    cell: ({ row, getValue }) => (
      <Link
        to="/entries/$entryId"
        params={{ entryId: row.original.id }}
        className="underline sm:whitespace-nowrap"
      >
        <time dateTime={getValue()}>{formatDate(getValue())}</time>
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

/** The entries must be the same array until they change. */
export function EntriesTable({ entries }: { entries: EntrySummary[] }) {
  const table = useTable({
    features,
    columns,
    data: entries,
    getRowId: ({ id }) => id,
  });

  return (
    <table className="mt-4 w-full border border-stone-200 bg-white text-left">
      <caption className="sr-only">Entries, newest first</caption>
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
      <tbody>
        {table.getRowModel().rows.map((row) => (
          <tr key={row.id} className="border-t border-stone-200 align-top">
            {row.getAllCells().map((cell) => (
              <td key={cell.id} className="px-3 py-2 wrap-anywhere">
                <table.FlexRender cell={cell} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
