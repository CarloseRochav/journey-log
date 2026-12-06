import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import {
  getStudyNoteOptions,
  getStudyNoteQueryKey,
  listStudyTopicsOptions,
  trashStudyNoteMutation,
} from "../../client/@tanstack/react-query.gen";
import type {
  GetStudyNoteError,
  NoteOut,
  TopicNode,
} from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { NotFound } from "../../components/NotFound";
import { shouldRetry } from "../../lib/api";
import { NoteEditor } from "./NoteEditor";
import { noteProblemOf } from "./noteForm";
import { invalidateNotes } from "./queries";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

export function NotePage({ noteId }: { noteId: string }) {
  const note = useQuery({
    ...getStudyNoteOptions({ path: { note_id: noteId } }),
    retry: (failures, error) =>
      !isMissing(error) && shouldRetry(failures, error),
    // The editor keeps its own copy: a refetch must not replace what is typed
    refetchOnWindowFocus: false,
  });
  const topics = useQuery(
    listStudyTopicsOptions({ query: { include_archived: true } }),
  );
  // Not once loaded: a note gone elsewhere must not take the typed text with it
  if (!note.data && note.isError && isMissing(note.error)) return <NotFound />;
  // Before the error: a failed refetch keeps the old data. The editor keeps the copy it
  // opened with; a newer one only changes the heading
  if (note.data && topics.data) {
    return <Note note={note.data} rows={topics.data} />;
  }
  if (note.isError || topics.isError) {
    return (
      <LoadError
        message="The note could not be loaded."
        onRetry={() => {
          if (note.isError) void note.refetch();
          if (topics.isError) void topics.refetch();
        }}
      />
    );
  }
  return <Loading />;
}

function Note({ note, rows }: { note: NoteOut; rows: TopicNode[] }) {
  const queryClient = useQueryClient();
  const trash = useMutation({
    ...trashStudyNoteMutation(),
    onSuccess: (saved) => {
      queryClient.setQueryData(
        getStudyNoteQueryKey({ path: { note_id: saved.id } }),
        saved,
      );
    },
    onSettled: () => invalidateNotes(queryClient),
  });
  const trashed = note.deleted_at !== null;
  const problem = noteProblemOf(trash.error);

  return (
    <>
      <p className="text-sm">
        <Link
          to="/study/$topicId"
          params={{ topicId: note.topic_id }}
          className="wrap-anywhere underline"
        >
          {note.topic_path.join(" › ")}
        </Link>
      </p>
      <div className="mt-2 mb-4 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold wrap-anywhere">
          {note.title ?? "Untitled note"}
        </h1>
        <button
          type="button"
          className={BUTTON}
          disabled={trash.isPending}
          onClick={() => {
            trash.mutate({
              path: { note_id: note.id },
              body: { trashed: !trashed },
            });
          }}
        >
          {trashed ? "Restore" : "Move to trash"}
        </button>
      </div>
      {trashed && (
        <p className="mb-4 text-muted">
          This note is in the trash. It is in no list until you restore it.
        </p>
      )}
      {problem && (
        <p role="alert" className="mb-4 text-danger">
          {problem}
        </p>
      )}
      <NoteEditor
        note={note}
        topicId={note.topic_id}
        rows={rows}
        onSaved={() => undefined}
      />
    </>
  );
}

/** The API answers an ID that is not a UUID with 422. The error is whatever arrived. */
function isMissing({ detail }: Partial<GetStudyNoteError>): boolean {
  return detail === "not_found" || Array.isArray(detail);
}
