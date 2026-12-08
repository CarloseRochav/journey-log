import { useMutation } from "@tanstack/react-query";

import { exportCsv, exportJson, exportNotes } from "../../client/sdk.gen";
import { fetchWithTimeout, isNotAuthenticated } from "../../lib/api";
import { EXPORT_TIMEOUT_MS, filenameFrom, saveBlob } from "../../lib/download";

/** Options of every export: a blob, so an error is thrown and never saved as a file. */
function options() {
  return {
    parseAs: "blob",
    throwOnError: true,
    fetch: fetchWithTimeout(EXPORT_TIMEOUT_MS),
  } as const;
}

/** The JSON export is typed as the document, but `parseAs` makes both a blob. */
function save(data: unknown, filename: string) {
  if (!(data instanceof Blob)) throw new Error("The export is not a file");
  saveBlob(data, filename);
}

export function DataPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Your data</h1>
      <p className="mt-2 text-muted">
        Download everything you have logged: entries, metrics, trackers, lapses,
        KPIs and study notes, archived, voided and trashed ones too.
      </p>
      <div className="mt-6 flex flex-col gap-6">
        <Download
          label="Download JSON"
          description="One document with every table, for backups and other programs."
          run={async () => {
            const { data, response } = await exportJson(options());
            save(data, filenameFrom(response, "journey-log.json"));
          }}
        />
        <Download
          label="Download CSV (zip)"
          description="One CSV per table, and daily.csv with a row per entry, for spreadsheets."
          run={async () => {
            const { data, response } = await exportCsv(options());
            save(data, filenameFrom(response, "journey-log.zip"));
          }}
        />
        <Download
          label="Download notes (Markdown zip)"
          description="Your study notes as Markdown files, one folder per topic, readable without the app. Notes in the trash are only in the JSON."
          run={async () => {
            const { data, response } = await exportNotes(options());
            save(data, filenameFrom(response, "journey-log-notes.zip"));
          }}
        />
      </div>
    </>
  );
}

interface DownloadProps {
  label: string;
  description: string;
  run: () => Promise<void>;
}

function Download({ label, description, run }: DownloadProps) {
  const download = useMutation({ mutationFn: run });
  // After a 401 main.tsx is already on the way to the login page
  const failed = download.isError && !isNotAuthenticated(download.error);

  return (
    <section>
      <button
        type="button"
        disabled={download.isPending}
        onClick={() => {
          download.mutate();
        }}
        className="rounded bg-primary px-4 py-2 text-on-primary disabled:opacity-50"
      >
        {download.isPending ? "Preparing…" : label}
      </button>
      <p className="mt-1 text-sm text-muted">{description}</p>
      {failed && (
        <p role="alert" className="mt-1 text-danger">
          The export failed. Try again.
        </p>
      )}
    </section>
  );
}
