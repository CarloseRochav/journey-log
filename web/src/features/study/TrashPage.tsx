import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import {
  listStudyTrashInfiniteOptions,
  trashStudyNoteMutation,
} from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { noteProblemOf } from "./noteForm";
import { invalidateNotes } from "./queries";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

function daysLeft(days: number): string {
  if (days === 0) return "removed the next time a note is trashed";
  return days === 1 ? "1 day left" : `${String(days)} days left`;
}

export function TrashPage() {
  const queryClient = useQueryClient();
  const trash = useInfiniteQuery({
    ...listStudyTrashInfiniteOptions(),
    // Not null, which the generated function takes for an object
    initialPageParam: {},
    getNextPageParam: (page) => page.next_cursor,
  });
  const restore = useMutation({
    ...trashStudyNoteMutation(),
    onSettled: () => invalidateNotes(queryClient),
  });
  const problem = noteProblemOf(restore.error);

  let content;
  if (trash.data) {
    const rows = trash.data.pages.flatMap((page) => page.notes);
    content =
      rows.length === 0 ? (
        <p className="mt-4 text-muted">The trash is empty.</p>
      ) : (
        <>
          <ul className="mt-4 flex flex-col gap-3">
            {rows.map((note) => (
              <li key={note.id} className="flex flex-wrap items-center gap-x-3">
                <Link
                  to="/study/notes/$noteId"
                  params={{ noteId: note.id }}
                  className="wrap-anywhere underline"
                >
                  {note.title ?? "Untitled note"}
                </Link>
                <span className="text-sm text-muted">
                  {note.note_date} · {note.topic_path.join(" › ")} ·{" "}
                  {daysLeft(note.days_left)}
                </span>
                <button
                  type="button"
                  className={BUTTON}
                  disabled={restore.isPending}
                  onClick={() => {
                    restore.mutate({
                      path: { note_id: note.id },
                      body: { trashed: false },
                    });
                  }}
                >
                  Restore
                </button>
              </li>
            ))}
          </ul>
          {trash.hasNextPage && (
            <button
              type="button"
              className={`${BUTTON} mt-3`}
              disabled={trash.isFetchingNextPage}
              onClick={() => {
                void trash.fetchNextPage();
              }}
            >
              {trash.isFetchingNextPage ? "Loading…" : "Load more"}
            </button>
          )}
        </>
      );
  } else if (trash.isError) {
    content = (
      <LoadError
        message="The trash could not be loaded."
        onRetry={() => {
          void trash.refetch();
        }}
      />
    );
  } else {
    content = <Loading />;
  }

  return (
    <>
      <h1 className="text-2xl font-semibold">Trash</h1>
      <p className="mt-2 text-sm text-muted">
        Notes stay here at least 30 days.
      </p>
      {problem && (
        <p role="alert" className="mt-2 text-danger">
          {problem}
        </p>
      )}
      {content}
    </>
  );
}
