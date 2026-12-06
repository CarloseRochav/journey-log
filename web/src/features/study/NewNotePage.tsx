import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";

import { listStudyTopicsOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { NotFound } from "../../components/NotFound";
import { NoteEditor } from "./NoteEditor";

export function NewNotePage({ topicId }: { topicId: string | undefined }) {
  const navigate = useNavigate();
  // With the archived ones: the picker shows paths, and an archived topic says why
  const topics = useQuery(
    listStudyTopicsOptions({ query: { include_archived: true } }),
  );

  if (topics.data) {
    const topic = topics.data.find((row) => row.id === topicId);
    if (!topic || topicId === undefined) return <NotFound />;
    return (
      <>
        <p className="text-sm">
          <Link
            to="/study/$topicId"
            params={{ topicId }}
            className="wrap-anywhere underline"
          >
            {topic.path.join(" › ")}
          </Link>
        </p>
        <h1 className="mt-2 mb-4 text-2xl font-semibold">New note</h1>
        <NoteEditor
          topicId={topicId}
          rows={topics.data}
          onSaved={(note) => {
            void navigate({
              to: "/study/notes/$noteId",
              params: { noteId: note.id },
              replace: true,
            });
          }}
        />
      </>
    );
  }
  if (topics.isError) {
    return (
      <LoadError
        message="The topics could not be loaded."
        onRetry={() => {
          void topics.refetch();
        }}
      />
    );
  }
  return <Loading />;
}
