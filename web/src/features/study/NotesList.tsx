import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { listStudyNotesInfiniteOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

interface NotesListProps {
  topicId: string;
  includeSubtopics: boolean;
}

/** The live notes of a topic, newest first, a page at a time. */
export function NotesList({ topicId, includeSubtopics }: NotesListProps) {
  const query = { topic_id: topicId, include_subtopics: includeSubtopics };
  const notes = useInfiniteQuery({
    ...listStudyNotesInfiniteOptions({ query }),
    // The first page: not null, which the generated function takes for an object
    initialPageParam: { query },
    getNextPageParam: (page) => page.next_cursor,
  });

  if (notes.data) {
    const rows = notes.data.pages.flatMap((page) => page.notes);
    if (rows.length === 0) {
      return <p className="mt-2 text-muted">No notes yet.</p>;
    }
    return (
      <>
        <ul className="mt-2 flex flex-col gap-2">
          {rows.map((note) => (
            <li key={note.id}>
              <Link
                to="/study/notes/$noteId"
                params={{ noteId: note.id }}
                className="wrap-anywhere underline"
              >
                {note.title ?? "Untitled note"}
              </Link>{" "}
              <span className="text-sm text-muted">
                {note.note_date}
                {note.topic_id !== topicId &&
                  ` · ${note.topic_path.join(" › ")}`}
                {note.minutes !== null && ` · ${String(note.minutes)} min`}
              </span>
            </li>
          ))}
        </ul>
        {notes.hasNextPage && (
          <button
            type="button"
            className={`${BUTTON} mt-3`}
            disabled={notes.isFetchingNextPage}
            onClick={() => {
              void notes.fetchNextPage();
            }}
          >
            {notes.isFetchingNextPage ? "Loading…" : "Load more"}
          </button>
        )}
      </>
    );
  }
  if (notes.isError) {
    return (
      <LoadError
        message="The notes could not be loaded."
        onRetry={() => {
          void notes.refetch();
        }}
      />
    );
  }
  return <Loading />;
}
